import {test} from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {SessionId} from '@deepseek-ai/dsh-session'
import {profile} from '../profiles/product.ts'
import {guard,envelope,type Binding} from '../plugins/product.ts'
import {Mock,response,tool} from './mock.ts'

test('P3 production fixed schema: phase guards deny early writes, main writes and child sends',async()=>{
 const root=await mkdtemp(join(tmpdir(),'p3-guard-')),calls:any[]=[]
 const ctx=await profile(root,{persona:'Approved',model:{base_url:'http://127.0.0.1:1',api_key_env:'PW_TEST_KEY',id:'synthetic',context_window:32000,max_tokens:1600}},async(_s,m,args)=>{calls.push([m,args]);return {status:'committed'}})
 const value=(kind:string)=>kind==='event'?{action:'create',value:{summary:'event',period_start:'2026-01-01',period_end:'2026-01-02'}}:kind==='knowledge'?{action:'create',value:{text:'synthetic',category:'term_definition',basis:'definition'}}:{id:'x',expected_revision:0,value:{entries:[]}}

 const mock=new Mock([
  tool('main-write','apply_profile_memory',value('profile')),tool('main-complete','complete_memory_stage',{outcome:'no_change'}),response('main done'),
  tool('early','apply_profile_memory',value('profile')),tool('event','apply_event_memory',value('event')),tool('send','send_group_message',{text:'bad'}),response('event done'),
  tool('profile','apply_profile_memory',value('profile')),tool('late-event','apply_event_memory',value('event')),response('profile done'),
  tool('knowledge','apply_knowledge_memory',value('knowledge')),tool('done','complete_memory_stage',{outcome:'committed'}),response('knowledge done')])
 ctx.llm.registerAdapter(['mock'],mock)
 try {
  const binding:Binding={role:'main',policy:'auto'}
  const h=await ctx.agents.create({sessionId:SessionId('guard'),agentOptions:{provider:'mock',model:'mock'},setup:(_c,a)=>{guard(a,binding)}})
  h.agent.followup(envelope('group',{text:'ordinary'}));await h.agent.whenIdle();assert.equal(calls.length,0)
  binding.role='extract';binding.policy='forbid'
  for(const phase of ['event','profile','knowledge']){binding.phase=phase;h.agent.followup(envelope('extraction_task',{phase}));await h.agent.whenIdle()}
  assert.deepEqual(calls.map(([name])=>name),['apply_event_memory','apply_profile_memory','apply_knowledge_memory','complete_memory_stage'])
  for(const request of mock.requests)assert.deepEqual(request.tools,mock.requests[0].tools)
  assert.match(JSON.stringify(h.agent.session.deriveMessages()),/memory_write_denied: actual_role=main actual_phase=none required_role=extract required_phase=profile reason=main_session_cannot_write/)
  assert.match(JSON.stringify(h.agent.session.deriveMessages()),/send denied/)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})

test('P3 cold incomplete-tool epoch requires explicit manual reset before the full tool contract',async()=>{
 const {schemas,assertToolContract}=await import('../plugins/product.ts')
 const root=await mkdtemp(join(tmpdir(),'p3-contract-'))
 const cfg={persona:'Approved',model:{base_url:'http://127.0.0.1:1',api_key_env:'PW_TEST_KEY',id:'synthetic',context_window:32000,max_tokens:1600}}
 const added=schemas.pop();let ctx:any
 try {
  ctx=await profile(root,cfg,async()=>({}));ctx.llm.registerAdapter(['mock'],new Mock([response('old epoch')]))
  const options={agentOptions:{provider:'mock',model:'mock'},setup:(_c:any,a:any)=>{guard(a,{role:'main',policy:'auto'})}}
  const old=await ctx.agents.create({sessionId:SessionId('old'),...options})
  old.agent.followup(envelope('group',{text:'old conversation'}));await old.agent.whenIdle();await ctx.sessions.flush(old.agent.session)
  await old.dispose();await ctx.fiber.dispose();schemas.push(added)
  ctx=await profile(root,cfg,async()=>({}))
  const denied=new Mock([]);ctx.llm.registerAdapter(['mock'],denied)
  const cold=await ctx.agents.resume({resumeSessionId:SessionId('old'),...options})
  assert.throws(()=>assertToolContract(cold.agent),/manual_epoch_required/)
  assert.match(JSON.stringify(cold.agent.session.deriveMessages()),/old conversation/)
  cold.agent.followup(envelope('group',{text:'must fail before provider'}));await cold.agent.whenIdle()
  assert.equal(denied.requests.length,0)
  await cold.dispose()
 }finally{
  if(!schemas.includes(added))schemas.push(added)
  if(ctx)await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})
 }
})

 test('P3 persisted complete schema and tool order, not just tool names, gate every step',async()=>{
 const {assertToolContract}=await import('../plugins/product.ts')
 const root=await mkdtemp(join(tmpdir(),'p3-order-'))
 const ctx=await profile(root,{persona:'Approved',model:{base_url:'http://127.0.0.1:1',api_key_env:'PW_TEST_KEY',id:'synthetic',context_window:32000,max_tokens:1600}},async()=>({}))
 const mock=new Mock([response('first')]);ctx.llm.registerAdapter(['mock'],mock)
 try {
  const h=await ctx.agents.create({sessionId:SessionId('ordered'),agentOptions:{provider:'mock',model:'mock'},setup:(_c,a)=>{guard(a,{role:'main',policy:'auto'})}})
  h.agent.followup(envelope('group',{text:'first'}));await h.agent.whenIdle()
  assertToolContract(h.agent)
  const header=structuredClone(h.agent.session.requestHeader()!)
  for(const mode of ['order','parameters','description']) {
   const changed=structuredClone(header)
   if(mode==='order')changed.tools!.reverse()
   else if(mode==='description')changed.tools![0].description+=' changed'
   else changed.tools![0].parameters={type:'object',properties:{changed:{type:'boolean'}}}
   h.agent.session.append('request/header',{header:changed,reason:'change'})
   assert.throws(()=>assertToolContract(h.agent),/manual_epoch_required/)
  }
  h.agent.followup(envelope('group',{text:'must not reach provider'}));await h.agent.whenIdle()
  assert.equal(mock.requests.length,1)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})

test('V403 evolution schema stays fixed; main/other phases denied, closed phase and other tools denied',async()=>{
 const root=await mkdtemp(join(tmpdir(),'v403-guard-')),calls:string[]=[]
 const ctx=await profile(root,{persona:'synthetic',model:{base_url:'http://127.0.0.1:1',api_key_env:'PW_TEST_KEY',id:'synthetic',context_window:32000,max_tokens:1600}},async(_s,m)=>{calls.push(m);return {status:'no_change'}})
 const args={expected_revision:1,operations:[]}
 const mock=new Mock([tool('main','apply_persona_evolution',args),response('done'),tool('wrong','apply_persona_evolution',args),response('done'),tool('read','read_memory',{kind:'event',query:'synthetic'}),tool('allowed','apply_persona_evolution',args),tool('again','apply_persona_evolution',args),response('done')])
 ctx.llm.registerAdapter(['mock'],mock)
 try{
  const binding:Binding={role:'main',policy:'auto'}
  const h=await ctx.agents.create({sessionId:SessionId('v403-guard'),agentOptions:{provider:'mock',model:'mock'},setup:(_c,a)=>{guard(a,binding)}})
  h.agent.followup(envelope('synthetic',{}));await h.agent.whenIdle()
  binding.role='extract';binding.phase='summary';h.agent.followup(envelope('synthetic',{}));await h.agent.whenIdle()
  binding.phase='evolution';h.agent.followup(envelope('synthetic',{}));await h.agent.whenIdle()
  assert.deepEqual(calls,['apply_persona_evolution'])
  const text=JSON.stringify(h.agent.session.deriveMessages());assert.match(text,/evolution_tool_only/);assert.match(text,/stage_closed/)
  for(const r of mock.requests)assert.deepEqual(r.tools,mock.requests[0].tools)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})
