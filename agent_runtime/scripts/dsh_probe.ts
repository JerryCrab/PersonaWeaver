/** 用户显式授权探针；读取凭据只留内存，捕获仅保存合成 payload，不含 headers。 */
import { readFile,writeFile,mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { createHash } from 'node:crypto'
import * as PiAi from '@deepseek-ai/dsh-llm-pi-ai'
import Attachment from '@deepseek-ai/dsh-attachment-local'
import Fs from '@deepseek-ai/dsh-fs-local'
import { SessionId } from '@deepseek-ai/dsh-session'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
import { profile } from '../tests/support/p0/profiles/p0.ts'
import { guard,envelope } from '../tests/support/p0/plugins/personaweaver.ts'
if(!process.argv[2] || !process.env.PW_MODEL_KEY || !process.env.PW_PROBE_BASE_URL) throw Error('output, PW_MODEL_KEY and PW_PROBE_BASE_URL required')
const out=resolve(process.argv[2]), endpoint=process.env.PW_PROBE_BASE_URL.replace(/\/$/,'')
const state=resolve(import.meta.dirname,'../.state/provider');await mkdir(state,{recursive:true})
process.env.DSH_HOME=state
const requests:any[]=[]
const requestBodies:any[]=[]
const wireResponses:any[]=[]
const captureTasks:Promise<void>[]=[]
let activeProbe="startup"
const nativeFetch=globalThis.fetch
function sanitize(data:any):any {
 if(typeof data==='string' && data.startsWith('data:image/')) return {inline_image_sha256:createHash('sha256').update(data).digest('hex'),bytes:data.length}
 if(typeof data==='string')return process.env.PW_MODEL_KEY ? data.replaceAll(process.env.PW_MODEL_KEY,'<redacted>') : data
 if(Array.isArray(data))return data.map(sanitize)
 if(data && typeof data==='object')return Object.fromEntries(Object.entries(data).map(([k,v])=>[k,sanitize(v)]))
 return data
}
globalThis.fetch=async(input:any,init:any)=>{
 const index=requests.length
 if(init?.body && typeof init.body==='string') {
  const body=JSON.parse(init.body)
  requests.push(sanitize(body));requestBodies.push(body)
 }
 const response=await nativeFetch(input,init)
 const url=new URL(typeof input==='string'?input:input.url ?? input.toString())
 const record:any={request_index:index,probe:activeProbe,method:init?.method ?? 'GET',endpoint_path:url.pathname,http_status:response.status}
 wireResponses.push(record)
 // 保留脱敏原始 usage，不经 dsh 归一化；clone 不妨碍真实流消费。
 const task=response.clone().text().then(body=>{
  if(response.headers.get('content-type')?.includes('text/event-stream')) {
   for(const line of body.split('\n')) {
    if(!line.startsWith('data:'))continue
    const raw=line.slice(5).trim();if(raw==='[DONE]')continue
    try {
     const event=JSON.parse(raw)
     if(event.type==='response.completed') {
      record.response_status=event.response.status
      record.usage_raw=event.response.usage ?? null
      record.output_raw=sanitize(event.response.output ?? [])
     }
     if(event.type==='error' || event.type==='response.failed')record.error=sanitize(event)
    } catch {record.parse_error=true}
   }
  } else {
   try {const data=JSON.parse(body);record.usage_raw=data.usage ?? null;record.output_raw=sanitize(data.output ?? []);record.error=sanitize(data.error ?? null)}
   catch {record.parse_error=true}
  }
 }).catch(error=>{record.capture_error=error.name})
 captureTasks.push(task)
 return response
}
const calls:any[]=[]
const deliveries:any[]=[]
const deliveryLedger=new Map<string,any>()
const ctx=await profile(resolve(state,'sessions'),async(session,method,args,operation)=>{
 let result:any
 if(method==='read_memory')result={memories:[]}
 else if(method==='send_group_message') {
  if(!deliveryLedger.has(operation)) {
   const delivery={operation,session,text:args.text,message_id:`synthetic-${deliveries.length+1}`}
   deliveries.push(delivery)
   deliveryLedger.set(operation,{status:'confirmed',message_id:delivery.message_id})
  }
  result=deliveryLedger.get(operation)
 } else throw Error('unexpected probe tool')
 calls.push({session,method,args,operation,result});return result
})
await ctx.plugin(Fs)
await ctx.plugin(Attachment,{dshHome:state})
await ctx.plugin(PiAi,{providers:{'pw-probe':{api:'openai-responses',baseURL:endpoint,apiKeyEnv:'PW_MODEL_KEY',retryPolicy:{mode:'normal',maxRetries:0},models:[{id:'deepseek-flash',input:['text','image'],reasoningEfforts:{off:null,high:'high'},contextWindow:32000,maxTokens:1600}]}}})
const outcomes:any[]=[]
try {
 const h=await ctx.agents.create({sessionId:SessionId(`probe-${Date.now()}`),agentOptions:{provider:'pw-probe',model:'deepseek-flash',maxTokens:1600},setup:(_ctx,agent)=>{guard(agent,{role:'main',policy:'auto'})}})
 const run=async(label:string,message:any)=>{
  activeProbe=label
  const before=h.agent.session.snapshotEvents().length
  h.agent.followup(message)
  const timer=setTimeout(()=>h.agent.cancel({kind:'hook',reason:'probe deadline'}),90000)
  try {await h.agent.whenIdle()} finally{clearTimeout(timer)}
  const events=h.agent.session.snapshotEvents().slice(before)
  outcomes.push({label,events:sanitize(events)})
 }
 await run('tool',envelope('group',{text:'This is synthetic mock delivery. Call send_group_message exactly once with text P0 hello. Then stop.'}))
 h.agent.model.select({provider:'pw-probe',model:'deepseek-flash',reasoningEffort:'high'} as any)
 await run('reasoning',envelope('group',{text:'Without tools, compute 17 times 23 and briefly state the result.'}))
 h.agent.model.select({provider:'pw-probe',model:'deepseek-flash',reasoningEffort:'off'} as any)
 const png=await readFile(resolve(import.meta.dirname,'../tests/visual-detail.png'))
 const ref=await ctx.attachments.saveImage({data:png,mediaType:'image/png',name:'visual-detail.png'} as any)
 await run('image',createUserMessage({source:{kind:'user'},content:[{type:'text',text:'Without tools, reply only with the number of large filled colored shapes. Do not transcribe labels or describe any other details.'},{type:'image',attachment:ref}]}))
 await run('image_followup',envelope('group',{text:'Without tools or a new image, read the four-character label below the blue circle in the earlier picture. Reply only with the label; if you cannot see it say unknown.'}))
 await h.dispose()
 // 对照：相同追问/文本历史，只删除原历史图；答案不应可从上一轮文字推断。
 const followupIndex=wireResponses.find(r=>r.probe==='image_followup')!.request_index
 const control=structuredClone(requestBodies[followupIndex])
 activeProbe='image_without_history_negative_control'
 control.stream=false
 control.input=control.input.map((item:any)=>Array.isArray(item.content)?{...item,content:item.content.filter((block:any)=>block.type!=='input_image')}:item)
 await globalThis.fetch(endpoint+'/responses',{method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${process.env.PW_MODEL_KEY}`},body:JSON.stringify(control),signal:AbortSignal.timeout(90000)})

} finally {
 await ctx.fiber.dispose()
 await Promise.all(captureTasks)
 globalThis.fetch=nativeFetch
 delete process.env.PW_MODEL_KEY
 await writeFile(out,JSON.stringify({route:'Responses/deepseek-flash',requests,wireResponses,calls,deliveries,outcomes,negative_control_request_index:requests.length-1},null,2))
}
console.log(JSON.stringify({requests:requests.length,outcomes:outcomes.map(x=>({label:x.label,last:x.events.at(-1)?.type}))}))
