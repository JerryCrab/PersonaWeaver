/** 完整 turn 尾部的最小重定位器；未知事件/跨截断引用拒绝，不猜测语义。 */
import { Session,SessionId,SessionSeq } from '@deepseek-ai/dsh-session'
import type { SessionEvent } from '@deepseek-ai/dsh-session'
export function rebaseTail(events:readonly SessionEvent[], boundary:number, dependencies:readonly SessionEvent[] = []) {
 if(events[boundary]?.type!=='turn/end' || events.at(-1)?.type!=='turn/end') throw Error('complete turn boundaries required')
 const tail=events.slice(boundary+1)
 const system=events.find(e=>e.type==='system/message')
 const header=events.slice(0,boundary+1).findLast(e=>e.type==='request/header')
 if(!system || !header) throw Error('missing stable head')
 const output:any[]=[];const mapping=new Map<number,number>()
 const firstTurn=tail.find(e=>e.type==='turn/start') as any
 const oldFirst=firstTurn?.data.turn ?? 1
 const add=(type:string,data:any)=>{output.push({type,data,seq:output.length,time:events[boundary].time})}
 add('turn/start',{turn:1});add('step/start',{turn:1,step:1})
 function copy(event:any,bootstrap=false) {
   const e=structuredClone(event)
   mapping.set(e.seq,output.length);e.seq=output.length
   const remap=(n:number)=>{if(!mapping.has(n))throw Error(`external reference ${n}`);return mapping.get(n)}
   if(e.data.turn!==undefined)e.data.turn=bootstrap?1:e.data.turn-oldFirst+2
   if(bootstrap && e.data.step!==undefined)e.data.step=1
   if(e.data.headerSeq!==undefined)e.data.headerSeq=remap(e.data.headerSeq)
   if(e.sourceEventSeqs)e.sourceEventSeqs=e.sourceEventSeqs.map(remap)
   if(e.surfaceOp && e.surfaceOp!=='append')e.surfaceOp={...e.surfaceOp,startSeq:remap(e.surfaceOp.startSeq),endSeq:remap(e.surfaceOp.endSeq)}
   output.push(e)
 }
 copy(system,true);copy(header,true)
 for(const dependency of dependencies)copy(dependency,true)
 add('step/end',{turn:1,step:1});add('turn/end',{turn:1,reason:{kind:'completed'}})
 const allowed=new Set(['agent/inbox/spliced','turn/start','turn/end','step/start','step/end','user/message','assistant/message','tool/call','tool/result','developer/message','request/header','request/context'])
 for(const event of tail) {
  if(!allowed.has(event.type))throw Error(`unsupported tail event ${event.type}`)
  copy(event)
 }
 // Session 验证 surface/引用；持久化 backend 另验证完整生命周期与工具配对。
 const validated=Session.create(SessionId('tail-validation'),output)
 return {seed:validated.snapshotEvents(),mapping:Object.fromEntries(mapping)}
}
