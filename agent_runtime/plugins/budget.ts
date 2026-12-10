/** 每个真实模型步骤前计量；只在已结算步骤之间拒绝，绝不截断或重放工具。 */
import {reserved,tokenLimit,estimatedBytes,imageData} from './limits.ts'
import {assembleContextFor} from '@deepseek-ai/dsh-agent'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
export function budgetGuard(ctx:any,agent:any,config:any){
 agent.ctx.on('agent/pre-step',async (_:any,next:any)=>{
  const decision=await next();if(decision.kind!=='enter')return decision
  const last=agent.session.deriveMessages().at(-1)
  if(!decision.messages.length&&last?.role==='assistant'&&!last.toolCalls?.length)return decision
  const assembly=await agent.ctx.systemPrompt.assemble(assembleContextFor(agent))
  const current=agent.session.requestHeader()
  const header=current??{config:{provider:'product',model:config.model.id,maxTokens:config.model.max_tokens},tools:assembly.tools}
  const measured=ctx.tokenMeter.measure(agent.session,header)
  let tokens=Math.max(measured.totalTokens,measured.surfaceTokens+Math.ceil(JSON.stringify(header.tools).length/4))
  if(!current)for(const update of assembly.systemUpdates(false))tokens+=ctx.tokenMeter.estimateMessage(update.message)
  for(const message of decision.messages)tokens+=ctx.tokenMeter.estimateMessage(message)
  let count=0,bytes=0
  for(const message of [...agent.session.deriveMessages(),...decision.messages])for(const b of message.content)if(b.type==='image'){
   const image=await ctx.attachments.readImage(b.attachment);count++;bytes+=image.data.byteLength
  }
  let imageError=''
  try{await imageData(ctx,[...agent.session.deriveMessages(),...decision.messages],config)}catch(e:any){imageError=e.message}
  const requestBytes=await estimatedBytes(ctx,[...agent.session.deriveMessages(),...decision.messages],header.tools)
  const limits=config.rotation
  const reason=imageError|| (requestBytes>(config.media?.request_body_bytes??41943040)?'model_request_body_estimate_exceeded':count>limits.media_count||bytes>limits.media_bytes?'context_image_budget_exceeded':'hard_watermark')
  if(imageError||tokens+reserved(config)>tokenLimit(config)||count>limits.media_count||bytes>limits.media_bytes||requestBytes>(config.media?.request_body_bytes??41943040)){
   agent.session.append('user/message',createUserMessage({source:{kind:'pw-budget-stop',tokens,count,bytes,requestBytes,reason} as any,content:[]}),{surfaceOp:'append'})
   await ctx.sessions.flush(agent.session)
   return {kind:'reject'}
  }
  return decision
 })
}
