/** 生产固定工具与权限；召回由协调器维护，不增加模型工具。 */
import { readFileSync } from 'node:fs'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
export const schemas=JSON.parse(readFileSync(new URL('../contracts/product-tools.json',import.meta.url),'utf8'))
// The host passes metadata from its validated startup catalog. Keep registration
// and cold-epoch contract checks on the identical effective schema snapshot.
if(process.env.PW_DECK_DESCRIPTION_PATH){
 const description=JSON.parse(readFileSync(process.env.PW_DECK_DESCRIPTION_PATH,'utf8'))
 if(typeof description!=='string'||!description.trim())throw Error('invalid_deck_description')
 schemas.find((s:any)=>s.name==='draw_cards').description+=description
}
export const name='personaweaver-product'
export const inject=['agents','tools']
export type DomainCall=(session:string,method:string,args:any,operation:string,signal?:AbortSignal)=>Promise<any>
export type Binding={role:'main'|'extract',policy:'auto'|'require'|'forbid',phase?:string,closedPhases?:Set<string>}
const bindings=new Map<string,Binding>()
const writeStages:Record<string,string>={apply_persona_evolution:'evolution',apply_event_memory:'event',apply_profile_memory:'profile',apply_knowledge_memory:'knowledge'}
function denied(name:string,binding:Binding|undefined,reason:string){return `memory_write_denied: actual_role=${binding?.role??'unbound'} actual_phase=${binding?.phase??'none'} required_role=extract required_phase=${writeStages[name]} reason=${reason}`}

export function guard(agent:Agent,binding:Binding) {
 bindings.set(agent.id,binding)
 agent.ctx.on('agent/pre-step',async (_event:any,next:any)=>{assertToolContract(agent);return next()})
 return agent.ctx.tools.guard(exec=>{
  if(exec.agent?.id!==agent.id)return writeStages[exec.name]?denied(exec.name,undefined,'inactive_extract_binding'):'unbound agent'
  if(binding.phase==='evolution'&&exec.name!=='apply_persona_evolution')return 'evolution_tool_only'
  if(exec.name==='send_group_message'&&binding.phase==='summary')return 'memory_write_denied: actual_role=extract actual_phase=summary required_role=main required_phase=main reason=summary_cannot_send'
  if(exec.name==='send_group_message'&&(binding.role!=='main'||binding.policy==='forbid'))return 'send denied'
  if(writeStages[exec.name]) {
   if(binding.role!=='extract')return denied(exec.name,binding,'main_session_cannot_write')
   if(binding.phase!==writeStages[exec.name])return denied(exec.name,binding,'phase_write_denied')
   if(binding.closedPhases?.has(binding.phase))return denied(exec.name,binding,'stage_closed')
  }
  if(exec.name==='complete_memory_stage'&&(binding.role!=='extract'||!['event','profile','knowledge'].includes(binding.phase??'')))return 'stage denied'
  if(['read_image','draw_cards'].includes(exec.name)&&binding.role!=='main')return 'main_session_only'
  if(exec.name==='request_memory_update'&&binding.role!=='main')return 'job denied'
 })
}
export function envelope(kind:string,data:any) {
 return createUserMessage({source:{kind:'user'},content:[{type:'text',text:JSON.stringify({kind,data})}]})
}
export function apply(ctx:Context,config:{call:DomainCall}) {
 ctx.on('agent/disposed',({agent})=>bindings.delete(agent.id))
 ctx.tools.guard(exec=>bindings.has(exec.agent?.id??'')?undefined:writeStages[exec.name]?denied(exec.name,undefined,'inactive_extract_binding'):'missing coordinator binding')
 for(const schema of schemas)ctx.tools.register({...schema,
  output:{schema:{type:'object',additionalProperties:true},render:(_args:any,value:any)=>schema.name==='read_image'&&value?.attachment?[{type:'text',text:`[image:${value.image_id}]`},{type:'image',attachment:value.attachment}]:[{type:'text',text:JSON.stringify(value)}]},
  execute:async(args:any,exec:any)=>{
   const result=await config.call(exec.agent.id,schema.name,args,`${exec.agent.id}:${exec.callId}`,exec.signal)
   if(schema.name==='apply_persona_evolution'||(schema.name==='complete_memory_stage'&&result?.status==='complete')){
    const binding=bindings.get(exec.agent.id);if(binding?.phase)(binding.closedPhases??=new Set()).add(binding.phase)
   }
   return result
  }})
}
export function httpDomain(url:string,token:string):DomainCall {
 return async(session,method,args,operation_id,signal)=>{
  signal?.throwIfAborted()
  // 一旦工具HTTP已发出，取消只能等领域结果；不能将仍在执行的写/发送误当结算。
  const tool=schemas.some((s:any)=>s.name===method)
  const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${token}`},
   body:JSON.stringify({version:1,session,method,args,operation_id}),signal:signal&&!tool?AbortSignal.any([signal,AbortSignal.timeout(method==='send_group_message'?75000:20000)]):AbortSignal.timeout(method==='send_group_message'?75000:20000)})
  const value=await response.json() as any
  if(!response.ok||!value.ok)throw Error(value.detail?.code==='memory_write_denied'?value.error:`domain ${value.error??response.status}: ${value.detail?.next_step??'check parameters'}${value.detail?.failure_id?' failure_id='+value.detail.failure_id:''}${value.detail?.failure_ids?' failure_ids='+JSON.stringify(value.detail.failure_ids):''}`)
  return value.result
 }
}

/** 工具全集版本升级必须显式新建 epoch，不能在旧会话中悄悄加工具。 */
export function assertToolContract(agent:Agent) {
 const header=agent.session.requestHeader()
 // system-prompt 默认按名称排序；比较整个有序 schema，不能排序旧日志掩盖顺序变更。
 const expected=[...schemas].sort((a:any,b:any)=>a.name<b.name?-1:a.name>b.name?1:0)
 const canonical=(value:any):any=>Array.isArray(value)?value.map(canonical):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])])):value
 // SQLite encode reorders JSON object keys in persisted rotation plans. Tool
 // array order and every schema value remain strict; object key order is not semantic.
 if(header && JSON.stringify(canonical(header.tools??[]))!==JSON.stringify(canonical(expected)))
  throw Error('tool_contract_changed_manual_epoch_required')
}
