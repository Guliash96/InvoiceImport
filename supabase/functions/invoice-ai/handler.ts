import { PDFDocument } from "npm:pdf-lib@1.17.1";
import extract from "./extract.json" with { type: "json" };

import segment from "./segment.json" with { type: "json" };

import regions from "./regions.json" with { type: "json" };

const base = Deno.env.get("SUPABASE_URL")!;
const service = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const reply = (value: unknown, status = 200) =>
  Response.json(value, { status, headers: { "cache-control": "no-store" } });
const fail = (error: string, status = 400) => reply({ error }, status);
const max = 9 * 1024 * 1024;
const hash = async (data: Uint8Array<ArrayBuffer>) =>
  Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
    (x) => x.toString(16).padStart(2, "0"),
  ).join("");

export async function handler(req: Request) {
  try {
    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204 });
    }
    const auth = req.headers.get("authorization");
    if (req.method !== "POST" || !auth?.startsWith("Bearer ")) {
      return fail("login", 401);
    }
    const user = await fetch(base + "/auth/v1/user", {
      headers: { authorization: auth, apikey: service },
      signal: AbortSignal.timeout(6000),
    });
    if (!user.ok) return fail("login", 401);
    const { id: u } = await user.json();
    if (!u) return fail("login", 401);
    const rpc = async (op: string, args: object) => {
      const r = await fetch(base + "/rest/v1/rpc/ai_service", {
        method: "POST",
        headers: {
          apikey: service,
          authorization: "Bearer " + service,
          "content-type": "application/json",
        },
        body: JSON.stringify({ op, u, args }),
        signal: AbortSignal.timeout(8000),
      });
      if (!r.ok) throw new Error(r.status === 403 ? "role" : "request");
      return await r.json();
    };
    if (!req.body || Number(req.headers.get("content-length")) > max) {
      return fail("size");
    }
    const decoder = new TextDecoder();
    let size = 0, raw = "";
    for await (const chunk of req.body) {
      size += chunk.length;
      if (size > max) return fail("size");
      raw += decoder.decode(chunk, { stream: true });
    }
    const { action, secret, firm, pdf, document, field } = JSON.parse(
      raw + decoder.decode(),
    );
    raw = "";
    if (action === "key") {
      if (
        typeof secret !== "string" || !/^[A-Za-z0-9._-]{20,256}$/.test(secret)
      ) return fail("invalid");
      await rpc("key", { secret });
      return reply({ ok: true });
    }
    if (!["check", "recognize", "segment", "locate", "crop"].includes(action)) return fail("invalid");
    if (action === "crop" && (typeof field !== "string" || !Object.hasOwn(regions.labels, field))) {
      return fail("invalid");
    }
    const cfg = await rpc(action === "check" ? "check" : "prepare", { firm });
    if (cfg.error) return fail(cfg.error);
    const url = "https://generativelanguage.googleapis.com/v1beta/models/" +
      cfg.model;
    const google = (path: string, body?: object, timeout = 10000) =>
      fetch(url + path, {
        headers: {
          "x-goog-api-key": cfg.key,
          "content-type": "application/json",
        },
        method: body ? "POST" : "GET",
        body: body ? JSON.stringify(body) : undefined,
        redirect: "error",
        signal: AbortSignal.timeout(timeout),
      });
    if (action === "check") {
      const meta = await google("");
      return meta.ok &&
          (await meta.json()).supportedGenerationMethods?.includes(
            "generateContent",
          )
        ? reply({ ok: true })
        : fail("model");
    }
    if (
      typeof pdf !== "string" || pdf.length > 8 * 1024 * 1024 ||
      !/^[0-9a-f]{64}$/.test(document)
    ) return fail("size");
    const decoded = atob(pdf);
    const bytes = new Uint8Array(decoded.length);
    for (let i = 0; i < decoded.length; i++) bytes[i] = decoded.charCodeAt(i);
    if (!pdf.startsWith("JVBERi0")) return fail("size");
    const doc = await PDFDocument.load(bytes, { updateMetadata: false });
    const pages = doc.getPages().length;
    if (
      pages < 1 || pages > 30 ||
      doc.catalog.Pages().Count().asNumber() !== pages
    ) return fail("size");
    const digest = await hash(bytes);
    if (action === "crop" && pages !== 1) return fail("size");
    const task = action === "segment" ? segment
      : action === "crop" ? {
        prompt: regions.retry + regions.labels[field as keyof typeof regions.labels],
        schema: regions.schema,
      }
      : action === "locate" ? {
        prompt: extract.prompt + regions.prompt,
        schema: {
          ...extract.schema,
          properties: {
            ...extract.schema.properties,
            items: {
              ...extract.schema.properties.items,
              items: {
                ...extract.schema.properties.items.items,
                properties: {
                  ...extract.schema.properties.items.items.properties,
                  supply: { type: "STRING", enum: regions.supply },
                },
              },
            },
            regions: regions.regions,
          },
          required: [...extract.schema.required, "regions"],
        },
      }
      : extract;
    const contents = [{
      parts: [{ text: task.prompt }, {
        inlineData: { mimeType: "application/pdf", data: pdf },
      }],
    }];
    const generationConfig = {
      responseMimeType: "application/json",
      responseSchema: task.schema,
      maxOutputTokens: action === "crop" ? 256 : 8192,
      thinkingConfig: { thinkingLevel: cfg.model === "gemini-3.8-flash" ? "LOW" : "MINIMAL" },
    };
    const count = await google(":countTokens", { contents }, 14000);
    if (!count.ok) return fail("model");
    const input = (await count.json()).totalTokens;
    if (!Number.isSafeInteger(input) || input < 1 || input > 32768) {
      return fail("size");
    }
    const deadline = Date.now() + 85000;
    for (let i = 0; i <= cfg.retries; i++) {
      const id = crypto.randomUUID();
      const hold = await rpc("reserve", {
        id,
        firm,
        model: cfg.model,
        pages,
        digest,
        document,
        input,
      });
      if (hold.error) return fail(hold.error);
      const start = Date.now();
      let status = 0, result, state = "unknown", tokens = {};
      try {
        const r = await google(":generateContent", {
          contents,
          generationConfig,
        }, Math.max(1, deadline - Date.now()));
        status = r.status;
        if (r.ok) {
          result = await r.json();
          const a = result.usageMetadata?.promptTokenCount,
            b = result.usageMetadata?.totalTokenCount;
          if (
            Number.isSafeInteger(a) && Number.isSafeInteger(b) && a > 0 &&
            b >= a
          ) {
            const cached = result.usageMetadata?.cachedContentTokenCount;
            tokens = { input: a, output: b - a, cached: Number.isSafeInteger(cached) && cached >= 0 && cached <= a ? cached : 0 };
            state = result.candidates?.[0]?.finishReason === "STOP"
              ? "ok"
              : "error";
          }
        } else if ([400, 401, 403, 404, 429].includes(status)) {
          state = "rejected";
        }
      } catch { /* Keep the hold on ambiguous transport failures. */ }
      const budget = await rpc("settle", {
        id,
        state,
        ...tokens,
        elapsed: Date.now() - start,
      });
      if (state === "ok") {
        return reply({ candidate: result.candidates[0], budget });
      }
      if (
        ![429, 500, 502, 503, 504].includes(status) || i === cfg.retries ||
        deadline - Date.now() < 12000
      ) {
        return reply({
          error: state === "unknown" ? "uncertain" : "model",
          budget,
        });
      }
      await new Promise((resolve) => setTimeout(resolve, 1000 * (i + 1)));
    }
    return fail("model");
  } catch (e) {
    return e instanceof Error && e.message === "role"
      ? fail("role", 403)
      : fail("request", 503);
  }
}
