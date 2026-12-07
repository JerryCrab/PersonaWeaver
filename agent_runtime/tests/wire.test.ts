import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import {mkdtemp,rm,readFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import * as PiAi from '@deepseek-ai/dsh-llm-pi-ai'
import Attachment from '@deepseek-ai/dsh-attachment-local'
import Fs from '@deepseek-ai/dsh-fs-local'
import {SessionId,Session,KNOWN_SESSION_EVENT_TYPES} from '@deepseek-ai/dsh-session'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
import {profile,persona} from './support/p0/profiles/p0.ts'
import {guard,envelope,retireMemory} from './support/p0/plugins/personaweaver.ts'

test('actual Responses serializer: retired memory absent, stable tools, image shared and recovered',async t=>{
 const root=await mkdtemp(join(tmpdir(),'pw-wire-'))
 const requests:any[]=[]
 const server=createServer(async(req,res)=>{
  const chunks=[];for await(const c of req)chunks.push(c)
  requests.push(JSON.parse(Buffer.concat(chunks).toString()))
  const item={type:'message',id:`msg_${requests.length}`,role:'assistant',content:[{type:'output_text',text:'synthetic reply',annotations:[]}]}
  const events=[{type:'response.created',response:{id:'response-test'}},
   {type:'response.output_item.added',output_index:0,item},
   {type:'response.output_item.done',output_index:0,item},
   {type:'response.completed',response:{id:'response-test',status:'completed',output:[item],usage:{input_tokens:10,output_tokens:2,total_tokens:12}}}]
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.end(events.map(e=>`data: ${JSON.stringify(e)}\n\n`).join(''))
 })
 await new Promise<void>(r=>server.listen(0,'127.0.0.1',r))
 const address=server.address() as any
 process.env.PW_WIRE_KEY='synthetic'
 const ctx=await profile(join(root,'sessions'),async()=>({memories:[{id:'one',kind:'person',revision:1,text:'retire this synthetic memory'}]}))
 t.after(async()=>{await ctx.fiber.dispose();await new Promise<void>(r=>server.close(()=>r()));await rm(root,{recursive:true,force:true});delete process.env.PW_WIRE_KEY})
 await ctx.plugin(Fs);await ctx.plugin(Attachment,{dshHome:root})
 await ctx.plugin(PiAi,{providers:{wire:{api:'openai-responses',baseURL:`http://127.0.0.1:${address.port}/v1`,apiKeyEnv:'PW_WIRE_KEY',models:[{id:'synthetic',input:['text','image']}],maxRequestImages:2}}})
 const png=await readFile(new URL('./synthetic.png',import.meta.url))
 const ref=await ctx.attachments.saveImage({data:png,mediaType:'image/png',name:'synthetic.png'})
 const h=await ctx.agents.create({sessionId:SessionId('wire-main'),agentOptions:{provider:'wire',model:'synthetic'},setup:(_ctx,agent)=>{guard(agent,{role:'main',policy:'auto'})}})
 h.agent.followup(createUserMessage({source:{kind:'user'},content:[{type:'text',text:'before image'},{type:'image',attachment:ref},{type:'text',text:'after image'}]}));await h.agent.whenIdle()
 const mem=h.agent.session.snapshotEvents().find(e=>e.type==='user/message'&&JSON.stringify(e.data).includes('retire this'))!
 assert.ok(mem)
 retireMemory(ctx,h.agent,mem.seq)
 guard(h.agent,{role:'extract',phase:'knowledge',policy:'forbid'})
 h.agent.followup(envelope('control',{text:'second question without image'}));await h.agent.whenIdle()
 assert.equal(requests.length,2)
 assert.match(JSON.stringify(requests[0]),/retire this/)
 assert.doesNotMatch(JSON.stringify(requests[1]),/retire this/)
 assert.deepEqual(requests[0].tools,requests[1].tools)
 const images=(r:any)=>r.input.flatMap((m:any)=>m.content??[]).filter((b:any)=>b.type==='input_image')
 assert.equal(images(requests[0]).length,1);assert.deepEqual(images(requests[0]),images(requests[1]))
 assert.ok(h.agent.session.snapshotEvents().every(e=>KNOWN_SESSION_EVENT_TYPES.has(e.type)))
 const session=h.agent.session;await h.dispose()
 const reader=await ctx.sessionPersistence.open(session.id,'read');const saved=await reader.read();await reader.close()
 const cold=Session.create(SessionId('cold'),saved.events)
 assert.deepEqual(cold.deriveMessages(),session.deriveMessages())
 // 新 attachment service 从磁盘恢复对象，子/恢复会话使用同一不可变附件引用。
 const fresh=await profile(join(root,'fresh'),async()=>({memories:[]}))
 try {
  await fresh.plugin(Fs);await fresh.plugin(Attachment,{dshHome:root})
  assert.deepEqual((await fresh.attachments.readImage(ref)).data,(await ctx.attachments.readImage(ref)).data)
  await fresh.plugin(PiAi,{providers:{wire:{api:'openai-responses',baseURL:`http://127.0.0.1:${address.port}/v1`,apiKeyEnv:'PW_WIRE_KEY',models:[{id:'synthetic',input:['text','image']}],maxRequestImages:2}}})
  const child=await fresh.agents.create({sessionId:SessionId('restored-child'),seed:saved.events,agentOptions:{provider:'wire',model:'synthetic'},setup:(_ctx,agent)=>{guard(agent,{role:'extract',phase:'knowledge',policy:'forbid'})}})
  child.agent.followup(envelope('control',{text:'cold followup'}));await child.agent.whenIdle()
  assert.deepEqual(images(requests[2]),images(requests[1]))
  assert.deepEqual(requests[2].tools,requests[1].tools)
  assert.doesNotMatch(JSON.stringify(requests[2]),/retire this/)
  // 首次、退场后、冷恢复子会话均只能包含产品 system，不能残留框架提示。
  for(const request of requests) {
   assert.ok(request.instructions === undefined || request.instructions === '')
   const system=request.input.filter((m:any)=>['system','developer'].includes(m.role))
   assert.equal(system.length,1)
   assert.equal(system[0].content,persona)
   assert.doesNotMatch(JSON.stringify(request.input),/You are an AI agent powered by DeepSeek Harness\.|Current runtime context\. This snapshot supersedes/)
  }
  child.agent.followup(createUserMessage({source:{kind:'user'},content:[{type:'image',attachment:ref},{type:'image',attachment:ref}]}))
  await child.agent.whenIdle()
  assert.equal(requests.length,3,'media limit must fail before HTTP and must not offload')
  assert.match(JSON.stringify(child.agent.session.snapshotEvents()),/IMAGE_OFFLOAD_REQUIRED/)
  assert.equal(child.agent.session.deriveMessages().flatMap(m=>m.content).filter(b=>b.type==='image').length,3)
  await child.dispose()
 } finally {await fresh.fiber.dispose()}
})
