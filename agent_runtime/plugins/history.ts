/** 只读持久日志：不创建 Agent、不 flush、不回放工具。游标固定一个已提交前缀。 */
import {SessionId} from '@deepseek-ai/dsh-session'
import {foldSurface,deriveEventMessage} from '@deepseek-ai/dsh-session/surface'

/** 纯投影，与活跃session共用原生surface语义；不注册session，不补现今配置。 */
export function effective(events:readonly any[],projections:readonly any[]=[]){
 const surface=foldSurface(events,projections)
 const items=surface.nodes.flatMap(seq=>{const message=deriveEventMessage(events[seq],surface.projectedMessages);return message?[{seq,type:events[seq].type,timestamp:events[seq].time,message}]:[]})
 const header=events.findLast(e=>e.type==='request/header')?.data.header??null
 return {items,header}
}
export async function history(ctx:any, req:any, live?:any) {
 const id=SessionId(req.session)
 if(!await ctx.sessionPersistence.stat(id))return {status:'unavailable',events:[],next:null}
 const handle=await ctx.sessionPersistence.open(id,'read')
 try {
  const all=(await handle.read()).events
  const boundary=req.boundary??all.length
  const offset=req.offset??0,limit=req.limit??50
  if(![boundary,offset,limit].every(Number.isSafeInteger)||boundary<0||boundary>all.length||offset<0||offset>boundary||limit<1||limit>100)throw Error('invalid_history_cursor')
  if(req.attachment_seq!==undefined){
   const event=all.find((e:any)=>e.seq===req.attachment_seq&&e.seq<boundary)
   const images:any[]=[]
   const walk=(v:any)=>{if(!v||typeof v!=='object')return;if(v.type==='image'&&v.attachment)images.push(v.attachment);else for(const x of Object.values(v))if(typeof x==='object')walk(x)}
   walk(event)
   const ref=images[req.image_index??0];if(!ref)throw Error('history_attachment_not_found')
   try {
    const image=await ctx.attachments.readImage(ref)
    return {status:'ready',mime:image.ref.mediaType,data:Buffer.from(image.data).toString('base64')}
   }catch{return {status:'unavailable',reason:'attachment_not_retained',placeholder:'[image:expired]'}}
  }
  const prefix=all.slice(0,boundary)
  let context:any
  try {
   const derived=effective(prefix,ctx.sessions.messageProjections)
   const start=req.context_offset??0
   if(!Number.isSafeInteger(start)||start<0||start>derived.items.length)throw Error('invalid_context_cursor')
   for(const item of derived.items.slice(start,start+limit)){(item as any).estimated_tokens=ctx.tokenMeter?.estimateMessage(item.message)??null}
   const liveEvents=live?.snapshotEvents()
   const matches=liveEvents?JSON.stringify(liveEvents)===JSON.stringify(prefix):null
   context={status:'ready',offset:start,total:derived.items.length,next:start+limit<derived.items.length?start+limit:null,
    items:derived.items.slice(start,start+limit),header:derived.header,
    consistency:matches===true?'live_matches_committed':matches===false?'live_differs_from_boundary':'no_live_session',
    notice:'由同一已提交边界还原的有效消息列表；含系统/人格、总结、记忆及聊天中仍有效的消息。退场/替换内容仅在事件区。这是该边界保留的上下文，不等于某次模型请求的精确输入。未提交生成内容、待注入信息及模型服务隐藏信息不包含；没有历史请求配置时不以当前配置补造。'}
  }catch(error){if(String(error).includes('invalid_context_cursor'))throw error;context={status:'unavailable',notice:'原生投影无法重建此历史边界；请查看持久事件，不以当前配置补造上下文。'}}
  const slice=all.slice(offset,Math.min(boundary,offset+limit))
  return {status:'ready',boundary,offset,next:offset+slice.length<boundary?offset+slice.length:null,
   tool_names:Object.fromEntries(prefix.filter((e:any)=>e.type==='tool/call').map((e:any)=>[e.data.callId,e.data.name])),
   context,parent:handle.header.parentSession??null,inherited:handle.inheritedEventCount,
   events:req.type?slice.filter((e:any)=>e.type===req.type):slice,
   coverage:'原生已提交事件前缀；含退场节点和内部输出。未提交流、Provider隐藏推理和已清理附件不包含；不是群发记录。'}
 }finally{await handle.close()}
}
