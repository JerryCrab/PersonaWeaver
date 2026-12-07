/** Standard launcher application for isolated P0 acceptance; no real adapter. */
import type { Context } from '@deepseek-ai/cordis'
import type {} from '@deepseek-ai/dsh-cmdline'
import { join } from 'node:path'
import assert from 'node:assert/strict'
import { SessionId } from '@deepseek-ai/dsh-session'
import { profile } from '../profiles/p0.ts'
import { guard, envelope, schemas } from '../plugins/personaweaver.ts'
import { Mock, response, tool } from '../../../mock.ts'
export const name='personaweaver-p0-launcher'
export async function apply(ctx:Context) {
  const exit=ctx.get('appExit'), ready=ctx.get('appReady')
  if (!exit || !ready) throw Error('standard launcher lifecycle required')
  const root=process.env.DSH_HOME
  if (!root) throw Error('isolated DSH_HOME required')
  const deliveries:any[]=[]
  await profile(join(root,'p0-sessions'),async (_session,method,args)=>{
    if(method==='read_memory')return {memories:[]}
    if(method!=='send_group_message')throw Error('unexpected mock operation')
    deliveries.push(args);return {status:'confirmed',message_id:'synthetic-launcher-1'}
  },ctx)
  await ctx.plugin({name:"personaweaver-p0-mock-runner",inject:["llm","agents"],apply(ctx:Context){
  const mock=new Mock([tool('launcher-call','send_group_message',{text:'launcher mock delivery'}),response('internal launcher answer')])
  ctx.llm.registerAdapter(['mock'],mock)
  // Execution starts only after the standard launcher commits startup.
  ready.onReady(()=>{void (async()=>{
    const h=await ctx.agents.create({sessionId:SessionId('launcher-main'),agentOptions:{provider:'mock',model:'mock'},setup:(_ctx,agent)=>{guard(agent,{role:'main',policy:'auto'})}})
    try {
      h.agent.followup(envelope('group',{text:'/compact ordinary non-mention'}));await h.agent.whenIdle()
      assert.equal(h.agent.status,'idle')
      assert.equal(h.agent.session.snapshotEvents().at(-1)?.type,'turn/end')
      assert.deepEqual(deliveries,[{text:'launcher mock delivery'}])
      for(const request of mock.requests)assert.deepEqual(request.tools.map((t:any)=>t.name),schemas.map((t:any)=>t.name).sort())
      assert.deepEqual(mock.requests[0].tools,mock.requests[1].tools)
      assert.equal(mock.requests.length,2)
      process.stdout.write(JSON.stringify({launcher:true,turn:'completed',requests:mock.requests.length,tools:mock.requests[0].tools.map((s:any)=>s.name),deliveries,internal_forwarded:false})+'\n')
    } finally {await h.dispose()}
    exit(0)
  })().catch(error=>{process.stderr.write(String(error)+'\n');exit(1)})})
  ctx.effect(()=>()=>{process.stderr.write('personaweaver-p0: disposed\n')})
  }})
}
