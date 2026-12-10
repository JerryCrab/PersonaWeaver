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

test('V402-0 maintenance replacement reach the actual provider wire',async()=>{
 const root=await mkdtemp(join(tmpdir(),'v402-image-')),requests:any[]=[]
 const server=createServer(async(req,res)=>{
  const chunks=[];for await(const c of req)chunks.push(c)
  requests.push(JSON.parse(Buffer.concat(chunks).toString()))
  const n=requests.length
  const item={type:'message',id:`msg_${n}`,role:'assistant',content:[{type:'output_text',text:'[image:img_synthetic] synthetic visible content',annotations:[]}]}
  const events=[{type:'response.created',response:{id:'r'}},{type:'response.output_item.added',output_index:0,item},{type:'response.output_item.done',output_index:0,item},{type:'response.completed',response:{id:'r',status:'completed',output:[item],usage:{input_tokens:10,output_tokens:2,total_tokens:12}}}]
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.end(events.map(e=>`data: ${JSON.stringify(e)}\n\n`).join(''))
 })
 await new Promise<void>(r=>server.listen(0,'127.0.0.1',r));process.env.PW_P2_KEY='synthetic'
 const cfg=config((server.address() as any).port);let ctx=await profile(root,cfg,async()=>({}))
 try {
  const options={agentOptions:{provider:'product',model:'synthetic'},setup:(_c:any,a:any)=>{guard(a,{role:'main',policy:'auto'})}}
  let h=await ctx.agents.create({sessionId:SessionId('media'),...options})
  const png=await readFile(new URL('./synthetic.png',import.meta.url))
  const ref=await ctx.attachments.saveImage({data:png,mediaType:'image/png',name:'synthetic'})
  h.agent.followup(createUserMessage({source:{kind:'user'},content:[{type:'text',text:'before'},{type:'image',attachment:ref},{type:'text',text:'after'}]}));await h.agent.whenIdle()
  const node=h.agent.session.snapshotEvents().find(e=>e.type==='user/message')!
  await h.agent.runMaintenance(async()=>{
   h.agent.session.append('user/message',createUserMessage({source:{kind:'user'},content:[{type:'text',text:'before'},{type:'text',text:'[image:img_synthetic]'},{type:'text',text:'after'}]}),{surfaceOp:{op:'replace',startSeq:node.seq,endSeq:node.seq},sourceEventSeqs:[node.seq]})
   await ctx.sessions.flush(h.agent.session)
  })
  await h.dispose();await ctx.fiber.dispose();ctx=await profile(root,cfg,async()=>({}))
  h=await ctx.agents.resume({resumeSessionId:SessionId('media'),...options})
  h.agent.followup(envelope('control',{text:'next request'}));await h.agent.whenIdle()
  assert.match(JSON.stringify(requests[0]),/input_image/)
  assert.doesNotMatch(JSON.stringify(requests[1]),/input_image|data:image/)
  assert.match(JSON.stringify(requests[1]),/img_synthetic/)
  assert.deepEqual(Buffer.from((await ctx.attachments.readImage(ref)).data),png)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await new Promise<void>(r=>server.close(()=>r()));await rm(root,{recursive:true,force:true});delete process.env.PW_P2_KEY}
})

import {MediaLifecycle} from '../plugins/media-lifecycle.ts'
import {chatSource} from '../plugins/context-payload.ts'
test('V402 four descriptions, same-turn send, visual read_image, retirement never replays send',async()=>{
 const root=await mkdtemp(join(tmpdir(),'v402-lifecycle-')),requests:any[]=[],sends:any[]=[]
 let ids:string[]=[],media:MediaLifecycle,agent:any
 const server=createServer(async(req,res)=>{
  const chunks=[];for await(const c of req)chunks.push(c);requests.push(JSON.parse(Buffer.concat(chunks).toString()))
  const n=requests.length
  const item=n===1||n===3?{type:'function_call',id:'fc_'+n,call_id:'call_'+n,name:n===1?'send_group_message':'read_image',arguments:JSON.stringify(n===1?{text:'synthetic group reply'}:{image_id:ids[0]})}:{type:'message',id:`msg_${n}`,role:'assistant',content:[{type:'output_text',text:ids.map(id=>`[image:${id}] synthetic visible image`).join('\n'),annotations:[]}]}
  const events=[{type:'response.created',response:{id:'r'}},{type:'response.output_item.added',output_index:0,item},{type:'response.output_item.done',output_index:0,item},{type:'response.completed',response:{id:'r',status:'completed',output:[item],usage:{input_tokens:10,output_tokens:2,total_tokens:12}}}]
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.end(events.map(e=>`data: ${JSON.stringify(e)}\n\n`).join(''))
 })
 await new Promise<void>(r=>server.listen(0,'127.0.0.1',r));process.env.PW_P2_KEY='synthetic'
 const cfg={...config((server.address() as any).port),media:{describe_threshold:3,request_body_bytes:41943040,cache_bytes:268435456}}
 const ctx=await profile(root,cfg,async(_session,method,args)=>{
  if(method==='send_group_message'){sends.push(args);return {status:'confirmed'}}
  if(method==='read_image')return media.read(agent,args.image_id)
  return {}
 })
 try{
  const h=await ctx.agents.create({sessionId:SessionId('lifecycle'),agentOptions:{provider:'product',model:'synthetic'},setup:(_c,a)=>{guard(a,{role:'main',policy:'auto'})}});agent=h.agent
  media=new MediaLifecycle(ctx,cfg,root);await media.initialize()
  const png=await readFile(new URL('./synthetic.png',import.meta.url))
  const content=await media.prepare(agent,1,[{type:'text',text:'once-only-body'},...Array.from({length:4},()=>({type:'image',inline:png.toString('base64'),mime:'image/png'}))])
  ids=(await media.status('lifecycle')).batches[0].images
  agent.followup(createUserMessage({source:chatSource(1),content}));await agent.whenIdle()
  assert.equal(sends.length,1)
  assert.equal(requests.length,2)
  assert.equal((await media.status('lifecycle')).batches[0].status,'describing')
  assert.equal(agent.session.deriveMessages().flatMap((m:any)=>m.content).filter((p:any)=>p.type==='image').length,4)
  const flush=ctx.sessions.flush.bind(ctx.sessions);let fail=true
  ctx.sessions.flush=async(...args:any[])=>{if(fail){fail=false;throw Error('synthetic flush failure')}return (flush as any)(...args)}
  await assert.rejects(media.finish(agent,1),/synthetic flush/)
  assert.equal((await media.status('lifecycle')).batches[0].status,'description_committed')
  media=new MediaLifecycle(ctx,cfg,root);await media.initialize()
  await media.finish(agent,1);await media.finish(agent,1)
  assert.equal((await media.status('lifecycle')).batches[0].status,'placeholders_committed')
  assert.equal(requests.length,2);assert.equal(sends.length,1)
  agent.followup(envelope('control',{text:'read image'}));await agent.whenIdle()
  assert.doesNotMatch(JSON.stringify(requests[2]),/input_image|data:image/)
  assert.match(JSON.stringify(requests[3]),/input_image/)
  await media.finish(agent,2)
  agent.followup(envelope('control',{text:'after read'}));await agent.whenIdle()
  assert.doesNotMatch(JSON.stringify(requests[4]),/input_image|data:image/)
  assert.equal(sends.length,1)
  assert.equal(JSON.stringify(requests[4]).split('once-only-body').length-1,1)
  await assert.rejects(media.read(agent,'img_foreign'),/image_not_found/)
  await h.dispose();await media.release('lifecycle',[])
  assert.equal((await media.status('lifecycle')).cache_bytes,0)
  await assert.rejects(media.read(agent,ids[0]),/image_epoch_expired/)
 }finally{await ctx.fiber.dispose();await new Promise<void>(r=>server.close(()=>r()));await rm(root,{recursive:true,force:true});delete process.env.PW_P2_KEY}
})

import {requireSharp} from '@deepseek-ai/dsh-attachment-local/src/sharp.ts'
import {Mock,response} from './mock.ts'
test('V402 threshold, missing descriptions, 15-image dimension admission and shared cold release',async()=>{
 const root=await mkdtemp(join(tmpdir(),'v402-boundaries-'))
 const cfg={...config(),media:{describe_threshold:3,request_body_bytes:41943040,cache_bytes:268435456},rotation:{media_count:24,media_bytes:25165824}}
 const ctx=await profile(root,cfg,async()=>({}));ctx.llm.registerAdapter(['mock'],new Mock([response('No IDs, deliberately incomplete')]))
 const handles:any[]=[]
 try{
  const make=async(id:string)=>{const h=await ctx.agents.create({sessionId:SessionId(id),agentOptions:{provider:'mock',model:'mock'},setup:(_c,a)=>{guard(a,{role:'main',policy:'auto'})}});handles.push(h);return h.agent}
  const a=await make('a'),b=await make('b'),large=await make('large')
  const png=await readFile(new URL('./synthetic.png',import.meta.url))
  const parts=(n:number,raw=png)=>Array.from({length:n},()=>({type:'image',inline:raw.toString('base64'),mime:'image/png'}))
  let media=new MediaLifecycle(ctx,cfg,root);await media.initialize()
  await media.prepare(a,1,parts(3));assert.equal((await media.status('a')).batches[0].status,'retained')
  const four=await media.prepare(b,2,parts(4));assert.equal((await media.status('b')).batches[0].status,'describing')
  b.followup(createUserMessage({source:chatSource(2),content:four}));await b.whenIdle()
  await assert.rejects(media.finish(b,2),/image_description_incomplete/)
  assert.equal(b.session.deriveMessages().flatMap((m:any)=>m.content).filter((p:any)=>p.type==='image').length,4)
  const custom=await make('custom');const customMedia=new MediaLifecycle(ctx,{...cfg,media:{...cfg.media,describe_threshold:1}},root+'/custom')
  await customMedia.initialize();await customMedia.prepare(custom,1,parts(2));assert.equal((await customMedia.status('custom')).batches[0].status,'describing')
  const sharp=requireSharp();const wide=await sharp({create:{width:5000,height:1,channels:3,background:'white'}}).png().toBuffer()
  const fourteen=await media.prepare(large,3,parts(14,wide))
  // Effective historical 14 images plus one new image must be rejected before followup.
  large.session.append('user/message',createUserMessage({source:chatSource(3),content:fourteen}),{surfaceOp:'append'})
  await assert.rejects(media.prepare(large,4,parts(1)),/image_dimension_budget_exceeded/)
  const foreign=join(root,'unowned.txt');const {writeFile}=await import('node:fs/promises');await writeFile(foreign,'keep')
  media=new MediaLifecycle(ctx,cfg,root);await media.initialize()
  const id=(await media.status('b')).batches[0].images[0]
  await media.release('a',[]);assert((await media.read(b,id)).attachment)
  await media.release('b',[]);await media.release('large',[])
  assert.equal(await readFile(foreign,'utf8'),'keep');assert.equal((await media.status('a')).cache_bytes,0)
 }finally{for(const h of handles)await h.dispose();await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})


test('V402 successful send followed by failed descriptions stays blocked on journal recovery without replay',async()=>{
 const root=await mkdtemp(join(tmpdir(),'v402-description-failure-')),requests:any[]=[],sends:any[]=[]
 const server=createServer(async(req,res)=>{
  const chunks=[];for await(const c of req)chunks.push(c);requests.push(JSON.parse(Buffer.concat(chunks).toString()))
  const item=requests.length===1?{type:'function_call',id:'fc',call_id:'call',name:'send_group_message',arguments:JSON.stringify({text:'confirmed before description failure'})}:{type:'message',id:'msg',role:'assistant',content:[{type:'output_text',text:'Incomplete description without image IDs',annotations:[]}]}
  const events=[{type:'response.created',response:{id:'r'}},{type:'response.output_item.added',output_index:0,item},{type:'response.output_item.done',output_index:0,item},{type:'response.completed',response:{id:'r',status:'completed',output:[item],usage:{input_tokens:10,output_tokens:2,total_tokens:12}}}]
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.end(events.map(e=>`data: ${JSON.stringify(e)}\n\n`).join(''))
 })
 await new Promise<void>(r=>server.listen(0,'127.0.0.1',r));process.env.PW_P2_KEY='synthetic'
 const cfg={...config((server.address() as any).port),media:{describe_threshold:3,request_body_bytes:41943040,cache_bytes:268435456}}
 const ctx=await profile(root,cfg,async(_s,method,args)=>{if(method==='send_group_message'){sends.push(args);return {status:'confirmed'}}return {}})
 try{
  const h=await ctx.agents.create({sessionId:SessionId('failed-description'),agentOptions:{provider:'product',model:'synthetic'},setup:(_c,a)=>{guard(a,{role:'main',policy:'auto'})}})
  let media=new MediaLifecycle(ctx,cfg,root);await media.initialize()
  const png=await readFile(new URL('./synthetic.png',import.meta.url))
  const content=await media.prepare(h.agent,1,Array.from({length:4},()=>({type:'image',inline:png.toString('base64'),mime:'image/png'})))
  h.agent.followup(createUserMessage({source:chatSource(1),content}));await h.agent.whenIdle()
  assert.equal(sends.length,1);assert.equal(requests.length,2)
  for(let retry=0;retry<2;retry++){
   await assert.rejects(media.finish(h.agent,1),/image_description_incomplete/)
   const state=await media.status('failed-description');assert.equal(state.batches[0].status,'describing');assert(state.cache_bytes>0)
   assert.equal(h.agent.session.deriveMessages().flatMap((m:any)=>m.content).filter((p:any)=>p.type==='image').length,4)
   media=new MediaLifecycle(ctx,cfg,root);await media.initialize()
  }
  assert.equal(sends.length,1);assert.equal(requests.length,2)
  await h.dispose()
 }finally{await ctx.fiber.dispose();await new Promise<void>(r=>server.close(()=>r()));await rm(root,{recursive:true,force:true});delete process.env.PW_P2_KEY}
})
