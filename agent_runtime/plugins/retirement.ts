import {memoryText,memorySource} from './context-payload.ts'
/** 空闲屏障中的单节点退场；operation ID 写入已知 user source 以恢复幂等。 */
import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
declare module '@deepseek-ai/dsh-llm' {
 interface MessageSourceMap {'pw-retirement':{kind:'pw-retirement',operation:string,memory:string,target:number}}
}
export async function retire(ctx:Context,agent:Agent,operation:string,target:number,memory:string) {
 await agent.whenIdle()
 return agent.runMaintenance(async signal=>{
  signal.throwIfAborted()
  const events=agent.session.snapshotEvents()
  const previous=events.find(e=>e.type==='user/message'&&(e.data.source as any)?.kind==='pw-retirement'&&(e.data.source as any)?.operation===operation)
  if(previous?.type==='user/message') {
   const source=previous.data.source as any
   if(source.target!==target||source.memory!==memory)throw Error('operation conflict')
   await ctx.sessions.flush(agent.session)
   return {status:'complete',seq:previous.seq}
  }
  const node=events.find(e=>Number(e.seq)===target)
  if(node?.type!=='user/message'||node.data.content.length!==1||node.data.content[0].type!=='text')throw Error('isolated memory required')
  const data=JSON.parse(node.data.content[0].text)
  if(data.kind!=='memory'||(node.data.source as any)?.memory_id!==memory||!agent.session.surface.nodes.includes(node.seq))throw Error('stale memory target')
  signal.throwIfAborted()
  const result=agent.session.append('user/message',createUserMessage({source:{kind:'pw-retirement',operation,memory,target},content:[]}),
   {surfaceOp:{op:'replace',startSeq:node.seq,endSeq:node.seq},sourceEventSeqs:[node.seq]})
  // append 成功不等于磁盘确认；调用方把 flush 错误记为 uncertain，恢复查 operation。
  await ctx.sessions.flush(agent.session)
  return {status:'complete',seq:result.seq}
 })
}

// Multi-node reconciliation shares one maintenance reservation. Each append has
// a durable identity so a partially flushed batch can resume without duplicates.
declare module '@deepseek-ai/dsh-llm' {
 interface MessageSourceMap {'pw-recall-notice':{kind:'pw-recall-notice',operation:string};'pw-load':{kind:'pw-load',operation:string,instance:string}}
}
export async function reconcile(ctx:Context,agent:Agent,plan:any) {
 await agent.whenIdle()
 return agent.runMaintenance(async signal=>{
  for(const item of plan.retire) {
   signal.throwIfAborted()
   const operation=plan.operation+':'+item.instance
   const events=agent.session.snapshotEvents()
   if(events.some(e=>e.type==='user/message'&&(e.data.source as any)?.operation===operation))continue
   const node=events.find(e=>Number(e.seq)===item.target)
   if(node?.type!=='user/message'||(node.data.source as any)?.instance!==item.instance)throw Error('load target conflict')
   if(!agent.session.surface.nodes.includes(node.seq))throw Error('load target no longer active')
   agent.session.append('user/message',createUserMessage({source:{kind:'pw-retirement',operation,memory:item.memory,target:item.target},content:[]}),
    {surfaceOp:{op:'replace',startSeq:node.seq,endSeq:node.seq},sourceEventSeqs:[node.seq]})
  }
  const changed=plan.retire.filter((item:any)=>item.reason!=='distance')
  if(changed.length&&!agent.session.snapshotEvents().some(e=>e.type==='user/message'&&(e.data.source as any)?.kind==='pw-recall-notice'&&(e.data.source as any)?.operation===plan.operation))
   agent.session.append('user/message',createUserMessage({source:{kind:'pw-recall-notice',operation:plan.operation},content:[{type:'text',text:JSON.stringify({kind:'memory_change',data:changed.map((x:any)=>({id:x.memory,status:x.reason})),instruction:plan.instruction})}]}),{surfaceOp:'append'})
  const nodes:Record<string,number>={}
  for(const item of plan.add) {
   signal.throwIfAborted()
   let node=agent.session.snapshotEvents().find(e=>e.type==='user/message'&&(e.data.source as any)?.instance===item.instance)
   if(!node)node=agent.session.append('user/message',createUserMessage({source:memorySource(plan.operation,item),content:[{type:'text',text:memoryText(item)}]}),{surfaceOp:'append'})
   nodes[item.instance]=Number(node.seq)
  }
  await ctx.sessions.flush(agent.session)
  return {nodes,positions:loadPositions(ctx,agent,nodes)}
 })
}

/** Token position at admission, independent of the later last-hit timestamp. */
export function loadPositions(ctx:Context,agent:Agent,nodes:Record<string,number>) {
 const measurement=ctx.tokenMeter.measure(agent.session),positions:Record<string,number>={}
 for(const [instance,seq] of Object.entries(nodes)){
  let position=0
  for(const node of measurement.nodes){if(Number(node.seq)===seq)break;position+=node.tokens}
  positions[instance]=position
 }
 return positions
}
