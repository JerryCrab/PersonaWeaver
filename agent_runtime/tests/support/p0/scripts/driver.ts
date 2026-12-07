/** 受 Python 管理的 P0 JSONL driver；stdout 只承载管理协议。 */
import { createInterface } from 'node:readline'
import { SessionId } from '@deepseek-ai/dsh-session'
import { buildForkSeed } from '@deepseek-ai/dsh-session/fork'
import { profile } from '../profiles/p0.ts'
import { guard,envelope,httpDomain } from '../plugins/personaweaver.ts'
import { Mock,response,tool } from '../../../mock.ts'
const ctx=await profile(process.env.PW_SESSION_ROOT!,httpDomain(process.env.PW_DOMAIN_URL!,process.env.PW_DOMAIN_TOKEN!))
// 仅隔离演示使用；产品模型接线不在管理请求里接受任意 URL/凭据。
ctx.llm.registerAdapter(['mock'],new Mock([
 tool('send-1','send_group_message',{text:'synthetic managed delivery'}),response('internal must not forward'),response('child internal')
]))
const handles=new Map<string,any>()
try {
 for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})) {
  let id:any=null
  try {
   if(Buffer.byteLength(line)>65536)throw Error('request too large')
   const req=JSON.parse(line);id=req.id
   if(req.version!==1)throw Error('protocol version')
   let result:any
   if(req.method==='create' || req.method==='fork') {
    if(handles.has(req.session))throw Error('duplicate session')
    let seed:any
    if(req.method==='fork') {
      const parent=handles.get(req.parent)?.agent
      if(!parent || parent.status!=='idle')throw Error('parent must be idle at completed turn')
      const events=parent.session.snapshotEvents()
      if(events.at(-1)?.type!=='turn/end')throw Error('complete turn required')
      seed=buildForkSeed(events,events.at(-1).seq)
    }
    const h=await ctx.agents.create({sessionId:SessionId(req.session),seed,agentOptions:{provider:'mock',model:'mock'},setup:(_ctx,agent)=>{guard(agent,req.binding)}})
    handles.set(req.session,h);result={session:req.session}
   } else if(req.method==='prompt') {
    const h=handles.get(req.session);if(!h)throw Error('unknown session')
    h.agent.followup(envelope(req.kind??'group',req.data));await h.agent.whenIdle()
    result={status:h.agent.status,history:h.agent.session.deriveMessages()}
   } else if(req.method==='shutdown') {
    process.stdout.write(JSON.stringify({version:1,id,ok:true,result:{stopped:true}})+'\n');break
   } else throw Error('unknown method')
   process.stdout.write(JSON.stringify({version:1,id,ok:true,result})+'\n')
  } catch(error) {process.stdout.write(JSON.stringify({version:1,id,ok:false,error:error instanceof Error?error.name:'Error'})+'\n')}
 }
} finally {
 for(const h of handles.values())await h.dispose()
 await ctx.fiber.dispose()
}
