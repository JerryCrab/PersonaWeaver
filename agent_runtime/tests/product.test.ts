import {test} from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {SessionId} from '@deepseek-ai/dsh-session'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
import {profile} from '../profiles/product.ts'
import {guard,envelope} from '../plugins/product.ts'
import {retire} from '../plugins/retirement.ts'

// 退场身份来自内部source；正文仅保存当前白名单投影，不再使用旧data.id。
const memory=(id:string,text:string)=>createUserMessage({
 source:{kind:'pw-load',operation:'fixture',instance:id,memory_id:id,projection_version:2} as any,
 content:[{type:'text',text:JSON.stringify({kind:'memory',data:{memory_type:'profile',ref:{kind:'profile',id},entries:[{text}]}})}],
})

test('production maintenance: operation replay, cold recovery, wrong target',async()=>{
 const root=await mkdtemp(join(tmpdir(),'pw-product-'))
 const config={persona:'Approved product persona',model:{base_url:'http://127.0.0.1:1/v1',api_key_env:'PW_TEST_KEY',id:'synthetic',context_window:32000,max_tokens:1600}}
 let ctx=await profile(root,config,async()=>({}))
 try {
  let h=await ctx.agents.create({sessionId:SessionId('maintenance'),setup:(_c,a)=>{guard(a,{role:'main',policy:'forbid'})}})
  const node=h.agent.session.append('user/message',memory('m','old content'),{surfaceOp:'append'})
  const neighbor=h.agent.session.append('user/message',envelope('group',{text:'preserve'}),{surfaceOp:'append'})
  await ctx.sessions.flush(h.agent.session)
  await assert.rejects(retire(ctx,h.agent,'wrong',Number(neighbor.seq),'m'))
  const first=await retire(ctx,h.agent,'op',Number(node.seq),'m')
  assert.equal((await retire(ctx,h.agent,'op',Number(node.seq),'m')).seq,first.seq)
  assert(!JSON.stringify(h.agent.session.deriveMessages()).includes('old content'))
  assert(JSON.stringify(h.agent.session.deriveMessages()).includes('preserve'))
  await h.dispose();await ctx.fiber.dispose()
  ctx=await profile(root,config,async()=>({}))
  h=await ctx.agents.resume({resumeSessionId:SessionId('maintenance'),setup:(_c,a)=>{guard(a,{role:'main',policy:'forbid'})}})
  assert.equal((await retire(ctx,h.agent,'op',Number(node.seq),'m')).seq,first.seq)
  await assert.rejects(retire(ctx,h.agent,'op',Number(node.seq),'other'))
  await h.dispose()
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})

test('production maintenance flush failure is replayable and waits behind active maintenance',async()=>{
 const root=await mkdtemp(join(tmpdir(),'pw-flush-'))
 const config={persona:'Approved product persona',model:{base_url:'http://127.0.0.1:1/v1',api_key_env:'PW_TEST_KEY',id:'synthetic',context_window:32000,max_tokens:1600}}
 const ctx=await profile(root,config,async()=>({}))
 try {
  const h=await ctx.agents.create({sessionId:SessionId('flush-test'),setup:(_c,a)=>{guard(a,{role:'main',policy:'forbid'})}})
  const node=h.agent.session.append('user/message',memory('m','retire only this'),{surfaceOp:'append'})
  await ctx.sessions.flush(h.agent.session)
  let release!:()=>void
  const barrier=h.agent.runMaintenance(async()=>await new Promise<void>(resolve=>{release=resolve}))
  let finished=false
  const pending=retire(ctx,h.agent,'op',Number(node.seq),'m').then(()=>{finished=true})
  await new Promise(resolve=>setTimeout(resolve,10));assert.equal(finished,false)
  release();await barrier;await pending
  const second=h.agent.session.append('user/message',memory('n','flush uncertain'),{surfaceOp:'append'})
  const original=ctx.sessions.flush.bind(ctx.sessions)
  ctx.sessions.flush=async()=>{throw Error('injected flush failure')}
  await assert.rejects(retire(ctx,h.agent,'uncertain',Number(second.seq),'n'))
  assert(!JSON.stringify(h.agent.session.deriveMessages()).includes('flush uncertain'))
  ctx.sessions.flush=original
  await retire(ctx,h.agent,'uncertain',Number(second.seq),'n')
  const matches=h.agent.session.snapshotEvents().filter(e=>e.type==='user/message'&&(e.data.source as any)?.operation==='uncertain')
  assert.equal(matches.length,1)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})
