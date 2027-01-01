import {handler} from "../supabase/functions/invoice-ai/handler.ts";
import {PDFDocument} from "npm:pdf-lib@1.17.1";

function check(ok: unknown) { if (!ok) throw Error("contract"); }
Deno.test("locate, blind crop, legacy and billing", async () => {
  const doc = await PDFDocument.create();
  doc.addPage();
  const pdf = await doc.saveAsBase64();
  const original = globalThis.fetch;
  let action = "";
  const calls:string[] = [];
  globalThis.fetch = async (url, init) => {
    const path = String(url);
    if (path.endsWith("/auth/v1/user")) return Response.json({id:"test"});
    const body = JSON.parse(init?.body as string);
    if (path.endsWith("/ai_service")) {
      calls.push(body.op);
      if(body.op==="prepare")return Response.json({key:"fake",retries:0,model:"test"});
      if(body.op==="reserve")check(body.args.pages===1);
      return Response.json({});
    }
    if(path.endsWith("countTokens"))return Response.json({totalTokens:400});
    const schema=body.generationConfig.responseSchema;
    if(action==="locate")check(schema.required.includes("regions")&&schema.properties.regions.type==="ARRAY");
    if(action==="recognize")check(!schema.properties.regions);
    if(action==="crop") {
      check(schema.required.join("")==="value");
      check(!JSON.stringify(body).includes("wrong-nip"));
      check(body.contents[0].parts[0].text.includes("Nabywca"));
    }
    return Response.json({usageMetadata:{promptTokenCount:400,totalTokenCount:430},candidates:[{finishReason:"STOP"}]});
  };
  function request(field:string){
    return new Request("https://local.invalid",{method:"POST",headers:{authorization:"Bearer test"},
      body:JSON.stringify({action,field,pdf,firm:"demo",document:"a".repeat(64),suggestion:"wrong-nip"})});
  }
  try {
    for(action of ["locate","crop","recognize"]){
      calls.length=0;
      check((await handler(request("buyer"))).ok);
      check(calls.join(",")==="prepare,reserve,settle");
    }
    action="crop";
    check(!(await handler(request("__proto__"))).ok);
  } finally {globalThis.fetch=original;}
});
