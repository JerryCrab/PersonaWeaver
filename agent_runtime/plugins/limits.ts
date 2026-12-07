/** 产品预算；不修改上游。原图字节与最终Provider JSON在同一请求上下文核验。 */
import {AsyncLocalStorage} from 'node:async_hooks'
export const MiB=1024*1024
export function limits(c:any){
 return {target:Math.min(c.rotation?.target_tokens??c.model.context_window,c.model.context_window),
  reserve:c.rotation?.reserve_tokens??256,hard:c.rotation?.hard_percent??90,
  extract:c.execution?.extract_output_tokens??c.model.max_tokens,summary:c.execution?.summary_output_tokens??c.model.max_tokens}
}
export function output(c:any,binding:any){const l=limits(c);return binding?.role==='extract'?(binding.phase==='summary'?l.summary:l.extract):c.model.max_tokens}
export function reserved(c:any){const l=limits(c);return Math.max(c.model.max_tokens,l.extract,l.summary)+l.reserve}
export function tokenLimit(c:any){const l=limits(c);return Math.floor(l.target*l.hard/100)}
type Wire={images:string[],limit:number,session:string,url:string,before?:(body:string)=>Promise<void>}
const wire=new AsyncLocalStorage<Wire>()
export const failures=new Map<string,string>()
export function checkedBody(body:any,images:string[],limit:number){
 let n=0
 const visit=(v:any)=>{if(!v||typeof v!=='object')return
  if(v.type==='input_image'){if(v.file_id||n>=images.length)throw Error('original_image_wire_mismatch');v.image_url=images[n++];v.detail='original'}
  else for(const x of Object.values(v))if(typeof x==='object')Array.isArray(x)?x.forEach(visit):visit(x)
 }
 visit(body)
 if(n!==images.length)throw Error('original_image_wire_mismatch')
 const text=JSON.stringify(body),bytes=Buffer.byteLength(text)
 if(bytes>Math.min(limit,48*MiB))throw Error('model_request_body_bytes_exceeded')
 return text
}
let installed=false
export function installWire(){
 if(installed)return;installed=true
 const original=globalThis.fetch
 globalThis.fetch=async (input,init)=>{
  const scope=wire.getStore()
  if(!scope||new URL(input instanceof Request?input.url:String(input)).href!==new URL(scope.url).href)return original(input,init)
  try{
   // 作用域仅包住Provider迭代；拒绝未知body形状，不能绕过最终测量。
   if(typeof init?.body!=='string')throw Error('unmeasurable_model_request')
   const body=checkedBody(JSON.parse(init.body),scope.images,scope.limit)
   try{await scope.before?.(body)}catch(error){failures.set(scope.session,'request_snapshot_persistence_failed');throw error}
   return await original(input,{...init,body})
  }catch(e:any){
   if(['original_image_wire_mismatch','model_request_body_bytes_exceeded','unmeasurable_model_request'].includes(e.message))failures.set(scope.session,e.message)
   throw e
  }
 }
}
export async function imageData(ctx:any,messages:any[],c:any){
 const images:string[]=[];let bytes=0
 for(const m of messages)for(const b of m.content??[])if(b.type==='image'){
  const image=await ctx.attachments.readImage(b.attachment),raw=Buffer.from(image.data)
  if(raw.length>Math.min(c.media?.single_image_bytes??32*MiB,32*MiB))throw Error('original_image_byte_budget_exceeded')
  if(Math.max(image.ref.width,image.ref.height)>(messages.flatMap((m:any)=>m.content??[]).filter((b:any)=>b.type==='image').length>=15?4096:8192))throw Error('image_dimension_budget_exceeded')
  bytes+=raw.length;images.push(`data:${image.ref.mediaType};base64,${raw.toString('base64')}`)
 }
 if(images.length>Math.min(c.rotation?.media_count??600,600)||bytes>Math.min(c.rotation?.media_bytes??64*MiB,64*MiB))throw Error('context_image_budget_exceeded')
 return images
}
export async function* wireStream(ctx:any,options:any,next:()=>AsyncIterable<any>,c:any,before?:(body:string)=>Promise<void>){
 const session=String(options.sessionId??'');failures.delete(session)
 let images:string[]
 try{images=await imageData(ctx,options.messages,c)}catch(e:any){failures.set(session,['original_image_byte_budget_exceeded','context_image_budget_exceeded','image_dimension_budget_exceeded'].includes(e.message)?e.message:'model_image_validation_failed');throw e}
 const state={images,session,before,url:c.model.base_url.replace(/\/$/,'')+'/responses',limit:c.media?.request_body_bytes??40*MiB}
 const iterator=wire.run(state,()=>next()[Symbol.asyncIterator]())
 try{while(true){const r=await wire.run(state,()=>iterator.next());if(r.done)return;if(r.value.type==='finish'&&r.value.reason?.failure?.code==='TIMEOUT')failures.set(session,'model_stream_idle_timeout');yield r.value}}
 finally{if(iterator.return)await wire.run(state,()=>iterator.return!())}
}
export function stageBudget(agent:any,c:any,binding:any){
 agent.ctx.on('agent/request',async (_:any,next:any)=>({...await next(),maxTokens:output(c,binding)}))
}
export async function settled(agent:any,seconds:number,reason:string){
 const timer=setTimeout(()=>{failures.set(String(agent.session.id),'model_task_deadline');agent.cancel({kind:'hook',reason})},seconds*1000)
 try{await agent.whenIdle()}finally{clearTimeout(timer)}
}
/** 接纳/seed保守预估（不是最终JSON精确值）；不把原图base64当文字token。 */
export async function estimatedBytes(ctx:any,messages:any[],tools:any){
 let bytes=65536+2*Buffer.byteLength(JSON.stringify({messages,tools}))
 for(const m of messages)for(const b of m.content??[])if(b.type==='image'){
  const image=await ctx.attachments.readImage(b.attachment);bytes+=4*Math.ceil(image.data.byteLength/3)
 }
 return bytes
}
