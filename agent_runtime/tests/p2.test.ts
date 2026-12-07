import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import {mkdtemp,rm,readFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {SessionId,SessionLogOffset} from '@deepseek-ai/dsh-session'
import {buildForkSeed} from '@deepseek-ai/dsh-session/fork'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
import {profile} from '../profiles/product.ts'
import {guard,envelope} from '../plugins/product.ts'
import {reconcile} from '../plugins/retirement.ts'

const config=(port=1)=>({persona:'P2 approved product persona',model:{base_url:`http://127.0.0.1:${port}/v1`,api_key_env:'PW_P2_KEY',id:'synthetic',context_window:32000,max_tokens:1600}})

test('P2 maintenance batch flush failure and cold replay never duplicate effective version',async()=>{
 const root=await mkdtemp(join(tmpdir(),'p2-flush-'));let ctx=await profile(root,config(),async()=>({}))
 try {
  let h=await ctx.agents.create({sessionId:SessionId('batch'),setup:(_c,a)=>{guard(a,{role:'main',policy:'forbid'})}})
  const plan={operation:'batch1',retire:[],add:[{instance:'i1',id:'m',revision:1,projection_version:2,visible:{memory_type:'profile',ref:{kind:'profile',id:'m'},entries:[{text:'old-memory'}]}}]}
  const flush=ctx.sessions.flush.bind(ctx.sessions);let fail=true
  ctx.sessions.flush=async(...args:any[])=>{if(fail){fail=false;throw Error('injected flush')}return (flush as any)(...args)}
  await assert.rejects(reconcile(ctx,h.agent,plan),/injected/)
  const first=await reconcile(ctx,h.agent,plan)
  assert.equal(JSON.stringify(h.agent.session.deriveMessages()).split('old-memory').length-1,1)
  const next={operation:'batch2',retire:[{instance:'i1',target:first.nodes.i1,memory:'m'}],add:[{instance:'i2',id:'m',revision:2,projection_version:2,visible:{memory_type:'profile',ref:{kind:'profile',id:'m'},entries:[{text:'new-memory'}]}}]}
  const append=h.agent.session.append.bind(h.agent.session);let partial=true
  h.agent.session.append=((...args:any[])=>{if(partial&&args[0]==='user/message'&&args[1].source?.instance==='i2'){partial=false;throw Error('partial append')};return (append as any)(...args)}) as any
  await assert.rejects(reconcile(ctx,h.agent,next),/partial append/)
  assert.doesNotMatch(JSON.stringify(h.agent.session.deriveMessages()),/old-memory|new-memory/)
  fail=true;await assert.rejects(reconcile(ctx,h.agent,next),/injected/)
  await reconcile(ctx,h.agent,next)
  await h.dispose();await ctx.fiber.dispose();ctx=await profile(root,config(),async()=>({}))
  h=await ctx.agents.resume({resumeSessionId:SessionId('batch'),setup:(_c,a)=>{guard(a,{role:'main',policy:'forbid'})}})
  await reconcile(ctx,h.agent,next)
  const text=JSON.stringify(h.agent.session.deriveMessages());assert.doesNotMatch(text,/old-memory/);assert.equal(text.split('new-memory').length-1,1)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})

test('P2 production parent/child inline image order, shared local bytes, permissions, cold prefix',async()=>{
 const root=await mkdtemp(join(tmpdir(),'p2-image-')),requests:any[]=[],calls:any[]=[]
 const server=createServer(async(req,res)=>{
  const chunks=[];for await(const c of req)chunks.push(c)
  requests.push(JSON.parse(Buffer.concat(chunks).toString()))
  // The child proposes a send; its fixed-schema guard must reject execution.
  const n=requests.length
  const item=n===3?{type:'function_call',id:'fc_child',call_id:'child-send',name:'send_group_message',arguments:JSON.stringify({text:'forbidden child send'})}:{type:'message',id:`msg_${n}`,role:'assistant',content:[{type:'output_text',text:'synthetic reply',annotations:[]}]}
  const events=[{type:'response.created',response:{id:'r'}},{type:'response.output_item.added',output_index:0,item},{type:'response.output_item.done',output_index:0,item},{type:'response.completed',response:{id:'r',status:'completed',output:[item],usage:{input_tokens:10,output_tokens:2,total_tokens:12}}}]
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.end(events.map(e=>`data: ${JSON.stringify(e)}\n\n`).join(''))
 })
 await new Promise<void>(r=>server.listen(0,'127.0.0.1',r));process.env.PW_P2_KEY='synthetic'
 const cfg=config((server.address() as any).port);let ctx=await profile(root,cfg,async(...args)=>{calls.push(args);return {}})
 const options={agentOptions:{provider:'product',model:'synthetic'},setup:(_c:any,a:any)=>{guard(a,{role:'main',policy:'auto'})}}
 try {
  const parent=await ctx.agents.create({sessionId:SessionId('parent'),...options})
  const png=await readFile(new URL('./synthetic.png',import.meta.url))
  const ref=await ctx.attachments.saveImage({data:png,mediaType:'image/png',name:'immutable-original'})
  parent.agent.followup(createUserMessage({source:{kind:'user'},content:[{type:'text',text:'before-image'},{type:'image',attachment:ref},{type:'text',text:'after-image'}]}));await parent.agent.whenIdle()
  parent.agent.followup(envelope('group',{text:'detail question without new image'}));await parent.agent.whenIdle()
  const events=parent.agent.session.snapshotEvents();assert.equal(events.at(-1)?.type,'turn/end')
  const child=await ctx.agents.create({sessionId:SessionId('child'),meta:{parentSession:parent.agent.session.id,isSeeded:true,delegationDepth:1},inheritedEventCount:SessionLogOffset(events.length),seed:buildForkSeed(events,events.at(-1)!.seq),agentOptions:options.agentOptions,setup:(_c,a)=>{guard(a,{role:'extract',phase:'none',policy:'forbid'})}})
  child.agent.followup(envelope('control',{text:'child detail question'}));await child.agent.whenIdle()
  assert.equal(calls.length,0);assert.match(JSON.stringify(child.agent.session.deriveMessages()),/send denied/)
  const images=(r:any)=>r.input.flatMap((m:any)=>Array.isArray(m.content)?m.content:[]).filter((b:any)=>b.type==='input_image')
  assert.equal(requests.length,4)
  await ctx.sessions.flush(parent.agent.session);await ctx.sessions.flush(child.agent.session)
  await parent.dispose();await child.dispose();await ctx.fiber.dispose();ctx=await profile(root,cfg,async(...args)=>{calls.push(args);return {}})
  const cold=await ctx.agents.resume({resumeSessionId:SessionId('child'),agentOptions:options.agentOptions,setup:(_c,a)=>{guard(a,{role:'extract',phase:'none',policy:'forbid'})}})
  assert.deepEqual(Buffer.from((await ctx.attachments.readImage(ref)).data),png)
  cold.agent.followup(envelope('control',{text:'cold detail question'}));await cold.agent.whenIdle()
  assert.equal(requests.length,5);assert.equal(calls.length,0)
  for(const request of requests){
   assert.equal(images(request).length,1);assert.deepEqual(images(request),images(requests[0]));assert.match(JSON.stringify(images(request)),new RegExp(png.toString('base64').replace(/[+]/g,'\\+')))
   assert.deepEqual(request.tools,requests[0].tools)
   assert.deepEqual(request.input.filter((m:any)=>['system','developer'].includes(m.role)).map((m:any)=>m.content),[cfg.persona])
   const text=JSON.stringify(request.input);assert(text.indexOf('before-image')<text.indexOf('input_image'));assert(text.indexOf('input_image')<text.indexOf('after-image'))
  }
  assert.deepEqual(requests[0].input,requests[1].input.slice(0,requests[0].input.length))
  assert.deepEqual(requests[3].input,requests[4].input.slice(0,requests[3].input.length))
  await cold.dispose()
 }finally{await ctx.fiber.dispose();await new Promise<void>(r=>server.close(()=>r()));await rm(root,{recursive:true,force:true});delete process.env.PW_P2_KEY}
})
