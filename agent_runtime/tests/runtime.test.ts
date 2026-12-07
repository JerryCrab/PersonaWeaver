import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp,rm,writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { SessionId,Session,SessionSeq } from '@deepseek-ai/dsh-session'
import { buildForkSeed } from '@deepseek-ai/dsh-session/fork'
import { profile } from './support/p0/profiles/p0.ts'
import { guard,envelope,retireMemory,pendingJobs,schemas } from './support/p0/plugins/personaweaver.ts'
import { Mock,response,tool } from './mock.ts'

async function fixture(t:any,script:any[]) {
 const root=await mkdtemp(join(tmpdir(),'pw-p0-'))
 const calls:any[]=[]
 const ctx=await profile(root,async(session,method,args,op)=>{
   calls.push({session,method,args,op})
   if(method==='read_memory') return {memories:[{kind:'person',id:'p1',revision:1,text:'synthetic old memory '.repeat(100)},{kind:'knowledge',id:'k1',revision:1,text:'unrelated retained memory'}]}
   if(method==='request_memory_update')return {status:'accepted',job_id:'job-1'}
   return {status:'confirmed',message_id:'mock-1'}
 })
 const mock=new Mock(script);ctx.llm.registerAdapter(['mock'],mock)
 t.after(async()=>{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})})
 return {ctx,mock,calls,root}
}

test('real dsh loop: normal message, pre-step recall, internal assistant, guard, completed first-turn fork',async t=>{
 const {ctx,mock,calls}=await fixture(t,[tool('job-call','request_memory_update',{kind:'knowledge',instruction:'remember synthetic fact'}),response('internal only'),tool('denied','send_group_message',{text:'must not send'}),response('child internal'),response('parent continues')])
 const handle=await ctx.agents.create({sessionId:SessionId('main'),agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'main',policy:'auto'})}})
 const main=handle.agent
 main.followup(envelope('group',{message_id:'first',text:'/compact ordinary non-mention',sender:'p1',timestamp:'2026-12-02T00:00:00Z'}))
 await main.whenIdle()
 assert.equal(pendingJobs.get(main.id)?.[0].status,'accepted')
 assert.equal(calls.filter(c=>c.method==='send_group_message').length,0)
 assert.match(JSON.stringify(mock.requests[0].messages),/memory.*group/)
 assert.match(JSON.stringify(main.session.deriveMessages()),/ordinary non-mention/)
 const events=main.session.snapshotEvents()
 assert.equal(events.at(-1)?.type,'turn/end')
 const seed=buildForkSeed(events,events.at(-1)!.seq)
 assert.match(JSON.stringify(seed),/job-call/)
 assert.match(JSON.stringify(seed),/first/)
 const child=await ctx.agents.create({sessionId:SessionId('child'),seed,agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'extract',phase:'knowledge',policy:'forbid'})}})
 child.agent.followup(envelope('control',{phase:'knowledge'}));await child.agent.whenIdle()
 assert.equal(calls.filter(c=>c.method==='send_group_message').length,0)
 assert.deepEqual(mock.requests[0].tools,mock.requests[2].tools)
 assert.equal(mock.requests[0].tools.length,schemas.length)
 main.followup(envelope('group',{message_id:'second',text:'parent still runs'}));await main.whenIdle()
 assert.match(JSON.stringify(main.session.deriveMessages()),/parent continues/)
 assert.doesNotMatch(JSON.stringify(child.agent.session.deriveMessages()),/parent still runs/)
 await child.dispose();await handle.dispose()
})

test('memory retirement survives actual JSONL cold recovery and decreases token meter',async t=>{
 const {ctx}=await fixture(t,[response('internal'),response('after retirement')])
 const h=await ctx.agents.create({sessionId:SessionId('retire'),agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'main',policy:'auto'})}})
 h.agent.followup(envelope('group',{text:'hello'}));await h.agent.whenIdle()
 const session=h.agent.session
 const memory=session.snapshotEvents().find(e=>e.type==='user/message'&&JSON.stringify(e.data).includes('synthetic old memory'))!
 assert.ok(memory)
 const group=session.snapshotEvents().find(e=>e.type==='user/message'&&JSON.stringify(e.data).includes('hello'))!
 assert.throws(()=>retireMemory(ctx,h.agent,group.seq),/isolated memory/)
 const before=ctx.tokenMeter.measure(session).totalTokens
 retireMemory(ctx,h.agent,memory.seq)
 // 隔离召回，避免测试把退场内容作为最新记忆重新装回。
 guard(h.agent,{role:'extract',phase:'knowledge',policy:'forbid'})
 h.agent.followup(envelope('control',{text:'continue'}));await h.agent.whenIdle()
 assert.doesNotMatch(JSON.stringify(session.deriveMessages()),/synthetic old memory/)
 assert.match(JSON.stringify(session.deriveMessages()),/unrelated retained memory/)
 assert.match(JSON.stringify(session.deriveMessages()),/hello/)
 assert.ok(ctx.tokenMeter.measure(session).totalTokens<before)
 await h.dispose()
 const reader=await ctx.sessionPersistence.open(session.id,'read')
 const recovered=await reader.read();await reader.close()
 const cold=Session.create(SessionId('cold'),recovered.events)
 assert.deepEqual(cold.deriveMessages(),session.deriveMessages())
 assert.equal(ctx.tokenMeter.measure(cold).totalTokens,ctx.tokenMeter.measure(session).totalTokens)
})

test('tail rebase persists paired tools, maps sourceEventSeqs, and never replays sent tools',async t=>{
 const {rebaseTail}=await import('./support/p0/plugins/tail.ts')
 const {ctx,mock,calls}=await fixture(t,[response('prefix'),tool('sent-tail','send_group_message',{text:'only once'}),response('tail done'),response('after replacement'),response('new epoch')])
 const h=await ctx.agents.create({sessionId:SessionId('tail-parent'),agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'main',policy:'auto'})}})
 h.agent.followup(envelope('group',{text:'prefix input'}));await h.agent.whenIdle()
 const boundary=h.agent.session.snapshotEvents().at(-1)!.seq
 h.agent.followup(envelope('group',{text:'tail input'}));await h.agent.whenIdle()
 const mem=h.agent.session.snapshotEvents().find(e=>e.seq>boundary && e.type==='user/message'&&JSON.stringify(e.data).includes('synthetic old memory'))!
 retireMemory(ctx,h.agent,mem.seq)
 guard(h.agent,{role:'extract',phase:'knowledge',policy:'forbid'})
 h.agent.followup(envelope('control',{text:'replace tail memory'}));await h.agent.whenIdle()
 const {seed,mapping}=rebaseTail(h.agent.session.snapshotEvents(),boundary)
 const replacement=seed.find(e=>e.type==='developer/message')!
 assert.equal(replacement.sourceEventSeqs?.[0],mapping[mem.seq])
 assert.equal(calls.filter(c=>c.method==='send_group_message').length,1)
 const fresh=await ctx.agents.create({sessionId:SessionId('tail-new'),seed,agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'main',policy:'auto'})}})
 fresh.agent.followup(envelope('group',{text:'new input'}));await fresh.agent.whenIdle()
 assert.equal(calls.filter(c=>c.method==='send_group_message').length,1)
 assert.doesNotMatch(JSON.stringify(fresh.agent.session.deriveMessages()),/prefix input/)
 assert.match(JSON.stringify(fresh.agent.session.deriveMessages()),/tail input/)
 await fresh.dispose()
 const reader=await ctx.sessionPersistence.open(SessionId('tail-new'),'read')
 const recovered=await reader.read();await reader.close()
 assert.ok(recovered.events.some(e=>e.type==='tool/result'))
 assert.throws(()=>rebaseTail(h.agent.session.snapshotEvents(),boundary-1),/complete turn/)
 await h.dispose()
})

test('parent continues while child model is waiting; main memory writes and forbid sends denied',async t=>{
 let release!:()=>void;let entered!:()=>void
 const waiting=new Promise<void>(r=>{release=r}), started=new Promise<void>(r=>{entered=r})
 const {ctx,calls,mock}=await fixture(t,[response('first'),async()=>{entered();await waiting;return response('child done')},
 tool('bad-write','apply_memory',{kind:'knowledge',expected_revision:0,text:'bad'}),tool('bad-send','send_group_message',{text:'bad'}),response('parent done')])
 const h=await ctx.agents.create({sessionId:SessionId('parallel-main'),agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'main',policy:'forbid'})}})
 h.agent.followup(envelope('group',{text:'first'}));await h.agent.whenIdle()
 const events=h.agent.session.snapshotEvents()
 const child=await ctx.agents.create({sessionId:SessionId('parallel-child'),seed:buildForkSeed(events,events.at(-1)!.seq),agentOptions:{provider:'mock',model:'mock'},setup:(_ctx:any,agent:any)=>{guard(agent,{role:'extract',phase:'knowledge',policy:'forbid'})}})
 child.agent.followup(envelope('control',{phase:'knowledge'}));await started
 try {
  h.agent.followup(envelope('group',{text:'during child'}));await h.agent.whenIdle()
  assert.notEqual(child.agent.status,'idle')
  assert.equal(calls.filter(c=>['apply_memory','send_group_message'].includes(c.method)).length,0)
  assert.deepEqual(mock.requests[1].tools,mock.requests[2].tools)
 } finally {release();await child.agent.whenIdle();await child.dispose();await h.dispose()}
})

test('persistence rejects unknown required events',async t=>{
 const {ctx}=await fixture(t,[])
 const session=Session.create(SessionId('unknown-required'))
 session.append('personaweaver/unsafe-critical' as any,{value:1} as any)
 const writer=await ctx.sessionPersistence.create(session.header)
 await writer.append(session.snapshotEvents());await writer.close()
 await assert.rejects(ctx.sessionPersistence.open(session.id,'read'),/unknown|unsupported/i)
})
