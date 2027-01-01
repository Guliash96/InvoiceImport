import {handler} from "../supabase/functions/invoice-ai/handler.ts";
import {PDFDocument} from "npm:pdf-lib@1.17.1";

function check(x: unknown) { if(!x) throw Error("contract"); }
Deno.test("authenticated segmentation, server page count, retry, settlement and no key disclosure",async()=>{
  const doc=await PDFDocument.create();
  doc.addPage();doc.addPage();
  const pdf=await doc.saveAsBase64();
  const secret="mock-value-not-a-provider-key";
  const original=globalThis.fetch;
  const calls:string[]=[];
  let blocked=false;
  let n=0;
  globalThis.fetch=async (url,init)=>{
    const path=String(url);
    if(path.endsWith("/auth/v1/user"))return Response.json({id:"stub"});
    const payload=JSON.parse(init?.body as string);
    if(path.endsWith("/ai_service")){
      calls.push(payload.op);
      check(!JSON.stringify(payload).includes(pdf));
      if(payload.op==="prepare")return Response.json({key:secret,retries:1,model:"gemini-3.5-flash-lite"});
      if(payload.op==="reserve"){
        check(payload.args.pages===2);
        if(blocked)return Response.json({error:"limit"});
      }
      if(payload.op==="settle")check(payload.args.state===(n===1?"rejected":"ok"));
      return Response.json({});
    }
    if(path.endsWith("countTokens"))return Response.json({totalTokens:1500});
    check(path.endsWith("generateContent"));
    check(payload.generationConfig.responseSchema.type==="ARRAY" && payload.generationConfig.responseSchema.items.properties.pages.type==="ARRAY");
    if(++n===1)return new Response("",{status:429});
    return Response.json({usageMetadata:{promptTokenCount:1500,totalTokenCount:1800},candidates:[{finishReason:"STOP"}]});
  };
  try{
    const request=()=>new Request("https://local.invalid",{method:"POST",headers:{authorization:"Bearer mock"},
      body:JSON.stringify({action:"segment",firm:"demo",pdf,document:"b".repeat(64),pages:1})});
    check((await handler(new Request("https://local.invalid"))).status===401);
    const r=await handler(request());
    const raw=await r.text();
    check(r.ok&&!raw.includes(secret)&&JSON.parse(raw).candidate.finishReason==="STOP");
    check(calls.join(",")==="prepare,reserve,settle,reserve,settle");
    blocked=true;
    check((await (await handler(request())).json()).error==="limit"&&n===2);
  }finally{ globalThis.fetch=original; }
});
