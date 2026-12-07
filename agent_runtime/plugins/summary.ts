/** 产品会话总结：复用持久 loop/flush，不能启用 stock coding compaction 或改旧主 surface。 */
import {settled} from './limits.ts'
import {envelope} from './product.ts'
export async function summarize(ctx:any,agent:any,binding:any,data:any,maxChars:number,seconds=1800) {
 const all=agent.session.snapshotEvents()
 const marker=all.findLast((e:any)=>e.type==='user/message'&&e.data.content?.some((b:any)=>{try{return JSON.parse(b.text).kind==='summary_task'}catch{return false}}))
 const collect=(events:any[])=>{
  const end=events.findLast(e=>e.type==='turn/end')
  if(end?.data.reason.kind!=='completed')throw Error('summary_incomplete')
  const last=events.findLast(e=>e.type==='assistant/message')
  if(!last||last.data.interrupted)throw Error('summary_incomplete')
  // 完整 turn 也可能由 max-tokens 结束；检查原始流的结束原因，不把截断文本当成果。
  const finish=(last.data.stream??[]).findLast((r:any)=>r.type==='chunk'&&r.chunk.type==='finish')?.chunk
  if(finish?.reason?.kind!=='stop')throw Error('summary_truncated_or_unfinished')
  const content=last.data.message.content
  if(content.some((b:any)=>b.type==='tool-call'))throw Error('summary_tool_instead_of_result')
  const text=content.filter((b:any)=>b.type==='text').map((b:any)=>b.text).join('\n').trim()
  if(!text||text.length>maxChars)throw Error('summary_empty_or_oversized')
  return {text,cursor:end.seq}
 }
 // 丢失 RPC/数据库提交回执时，先恢复同一分支持久成果，避免再调用模型。
 if(marker){let result;try{result=collect(all.filter((e:any)=>e.seq>marker.seq))}catch{}
  if(result){await ctx.sessions.flush(agent.session);return result}
 }
 binding.phase='summary'
 const before=agent.session.snapshotEvents().length
 agent.followup(envelope('summary_task',data))
 try{await settled(agent,seconds,'summary deadline')}finally{binding.phase='none'}
 const result=collect(agent.session.snapshotEvents().slice(before))
 await ctx.sessions.flush(agent.session)
 return result
}
