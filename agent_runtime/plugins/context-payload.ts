/** Python白名单是唯一领域投影；内部身份只在source，缺失投影拒绝装载。 */
export const memoryText=(item:any)=>{if(!item.visible)throw Error('context_projection_required');return JSON.stringify({kind:'memory',data:item.visible})}
export const memorySource=(operation:string,item:any)=>({kind:'pw-load',operation,instance:item.instance,memory_id:item.id,projection_version:item.projection_version}) as any

/** 聊天白名单；平台聚合text只供检索/存储，不能再与原始文本片段一起发给模型。 */
const select=(value:any,keys:string[])=>Object.fromEntries(keys.filter(k=>value?.[k]!==undefined&&value[k]!==null&&value[k]!=='').map(k=>[k,value[k]]))
export function chatPayload(data:any,policy:string){
 const segments=Array.isArray(data.segments)?data.segments:[]
 const header:any=select(data,['sender_id','sender_name','message_id','timestamp'])
 // 有位置的mention/reply只在片段中表达；无对应片段才保留平台聚合元信息。
 if(!segments.some((s:any)=>s.type==='at'))Object.assign(header,select(data,['mentions']))
 if(!segments.some((s:any)=>s.type==='reply'))Object.assign(header,select(data,['reply_to']))
 if(data.reply_snapshot)header.reply_snapshot=select(data.reply_snapshot,['status','message_id','platform_message_id','sender_id','sender_name','plain_text'])
 const parts:any[]=segments.map((s:any)=>{
  const d=s.data&&typeof s.data==='object'?s.data:s
  if(s.type==='text')return {type:'text',text:JSON.stringify({kind:'chat_text',data:{text:typeof d.text==='string'?d.text:''}})}
  if(s.type==='image'){
   if(!s.inline||!s.mime)throw Error('chat_original_image_required')
   return {type:'image',inline:s.inline,mime:s.mime}
  }
  if(s.type==='at')return {type:'text',text:JSON.stringify({kind:'chat_mention',data:{id:String(d.qq??d.id??'')}})}
  if(s.type==='reply')return {type:'text',text:JSON.stringify({kind:'chat_reply',data:{message_id:String(d.id??'')}})}
  return {type:'text',text:JSON.stringify({kind:'chat_segment',data:{type:String(s.type??'unknown'),...select(d,['id','name','text'])}})}
 })
 if(!segments.some((s:any)=>s.type==='text')&&typeof data.text==='string'&&data.text){
  if(segments.length)header.text_placement='aggregate_fallback_after_segments_order_unknown'
  parts.push({type:'text',text:JSON.stringify({kind:'chat_text',data:{text:data.text}})})
 }
 return [{type:'text',text:JSON.stringify({kind:'group',control:{reply_policy:policy},data:header})},...parts]
}
export const chatSource=(seq:number)=>({kind:'pw-chat' as const,input_seq:seq})
export const chatSequence=(event:any)=>event.type==='user/message'&&event.data.source?.kind==='pw-chat'?event.data.source.input_seq:undefined
declare module '@deepseek-ai/dsh-llm' {
 interface MessageSourceMap {'pw-chat':{kind:'pw-chat',input_seq:number};'pw-continuation':{kind:'pw-continuation',input_seq:number}}
}
