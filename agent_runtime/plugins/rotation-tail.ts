import {memoryText,memorySource} from './context-payload.ts'
import {estimatedBytes} from './limits.ts'
/** 完整边界尾部重建；旧工具只作为持久历史导入，绝不执行。 */
import {assembleContextFor} from '@deepseek-ai/dsh-agent'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
export function tailEvents(agent:any,start:number) {
 const events=agent.session.snapshotEvents(),boundary=events.find((e:any)=>e.seq===start)
 if(boundary?.type!=='turn/end'||boundary.data.reason.kind!=='completed')throw Error('invalid_snapshot_boundary')
 const end=events.findLast((e:any)=>e.type==='turn/end')
 const budgetClosed=end?.data.reason.kind==='blocked'&&events.some((e:any)=>e.seq<end.seq&&e.seq>events.findLast((x:any)=>x.type==='turn/start')!.seq&&e.data.source?.kind==='pw-budget-stop')
 if(!end||(end.data.reason.kind!=='completed'&&!budgetClosed))throw Error('tail_not_at_complete_boundary')
 const active=new Set(agent.session.surface.nodes)
 const accepted=new Set(['turn/start','turn/end','step/start','step/end','assistant/message','tool/call','tool/result','user/message'])
 // Maintenance replacements may occur after turn/end. Project them back to
 // their original logical position so a retired tool result remains paired.
 const replacement=new Map<number,any>()
 for(const e of events)if(active.has(e.seq)&&e.surfaceOp&&e.surfaceOp!=='append'){
  const visit=(seq:number)=>{replacement.set(seq,e);const old=events.find((x:any)=>x.seq===seq);if(old?.surfaceOp&&old.surfaceOp!=='append')for(const source of old.sourceEventSeqs??[])visit(source)}
  for(const source of e.sourceEventSeqs??[])visit(source)
 }
 const tail=events.filter((e:any)=>e.seq>start&&e.seq<=end.seq&&accepted.has(e.type)).map((e:any)=>replacement.has(e.seq)?{...replacement.get(e.seq),seq:e.seq,logicalReplacement:true}:e).filter((e:any)=>{
  if(['assistant/message','tool/result','user/message'].includes(e.type)&&!active.has(e.seq)&&!e.logicalReplacement)return false
  if(e.type==='user/message'){
   if(['pw-load','pw-retirement','pw-recall-notice'].includes(e.data.source?.kind))return false
   if(e.data.content?.some((b:any)=>{try{return ['memory','conversation_summary'].includes(JSON.parse(b.text).kind)}catch{return false}}))return false
  }
  return true
 })
 // 接纳完整 turn，不允许缺失工具结果、孤立结果或不完整尾部悄悄进入新 epoch。
 const calls=new Set<string>(),results=new Set<string>()
 for(const e of tail){if(e.type==='tool/call')calls.add(e.data.callId);if(e.type==='tool/result')results.add(e.data.message.toolCallId)}
 if(calls.size!==results.size||[...calls].some(id=>!results.has(id)))throw Error('tail_tool_pair_mismatch')
 return {end:end.seq,events:tail}
}
export async function installTail(ctx:any,agent:any,plan:any){
 return agent.runMaintenance(async()=>{
  const old=agent.session.snapshotEvents()
  if(old.length){
   const marker=old.find((e:any)=>e.type==='user/message'&&e.data.source?.kind==='pw-rotation-checkpoint')
   if(!marker||marker.data.source.job!==plan.job_id)throw Error('candidate_install_incomplete')
   await ctx.sessions.flush(agent.session);return marker.data.source.result
  }
  agent.session.append('turn/start',{turn:1})
  agent.session.append('step/start',{turn:1,step:1})
  const assembly=await ctx.systemPrompt.assemble(assembleContextFor(agent))
  for(const update of assembly.systemUpdates(false))agent.session.append('system/message',{turn:1,step:1,message:update.message},update.intent)
  agent.session.append('request/header',{header:plan.header,reason:'initial'})
  agent.session.append('user/message',createUserMessage({source:{kind:'user'},content:[{type:'text',text:JSON.stringify({kind:'conversation_summary',text:plan.summary})}]}),{surfaceOp:'append'})
  const nodes:Record<string,number>={}
  for(const load of plan.loads){
   const e=agent.session.append('user/message',createUserMessage({source:memorySource(plan.job_id,load),content:[{type:'text',text:memoryText(load)}]}),{surfaceOp:'append'})
   nodes[load.instance]=e.seq
  }
  agent.session.append('step/end',{turn:1,step:1})
  agent.session.append('turn/end',{turn:1,reason:{kind:'completed'}})
  const turns=new Map<number,number>()
  const mapping:Record<string,number>={}
  for(const event of plan.events){
   const data=structuredClone(event.data)
   // 旧请求的usage留在原始审计日志，不能成为压缩后新前缀的计量基线。
   if(event.type==='assistant/message')delete data.usage
   if(data.turn!==undefined){if(!turns.has(data.turn))turns.set(data.turn,turns.size+2);data.turn=turns.get(data.turn)}
   const surface=['user/message','assistant/message','tool/result'].includes(event.type)
   const next=agent.session.append(event.type,data,surface?{surfaceOp:'append'}:undefined)
   mapping[event.seq]=next.seq
  }
  // 附件引用共享同一本地 store，逐张读取确认权限/字节仍可用。
  let mediaCount=0,mediaBytes=0
  for(const m of agent.session.deriveMessages())for(const b of m.content)if(b.type==='image'){
   const image=await ctx.attachments.readImage(b.attachment);mediaCount++;mediaBytes+=image.data.byteLength
  }
  const requestBytes=await estimatedBytes(ctx,agent.session.deriveMessages(),plan.header?.tools??[])
  const measurement=ctx.tokenMeter.measure(agent.session)
  if(measurement.totalTokens+plan.output_reserve>plan.token_limit||mediaCount>plan.media_count||mediaBytes>plan.media_bytes||requestBytes>(plan.request_body_bytes??41943040))throw Error('candidate_budget_exceeded')
  const result={mapping,nodes,measurement,mediaCount,mediaBytes}
  agent.session.append('user/message',createUserMessage({source:{kind:'pw-rotation-checkpoint',job:plan.job_id,result} as any,content:[]}),{surfaceOp:'append'})
  await ctx.sessions.flush(agent.session)
  return result
 })
}
