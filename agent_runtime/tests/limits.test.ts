import test from 'node:test'
import assert from 'node:assert/strict'
import {checkedBody,tokenLimit,reserved,output,MiB} from '../plugins/limits.ts'
import {saveOriginal} from '../plugins/original-image.ts'
import {profile} from '../profiles/product.ts'
import {mkdtemp,readFile,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
const c={model:{context_window:1048576,max_tokens:8192},rotation:{target_tokens:262144,hard_percent:90,reserve_tokens:8192},execution:{extract_output_tokens:32768,summary_output_tokens:16384}}
test('product original storage roundtrips GIF bytes and cold native attachment reads',async()=>{
 const root=await mkdtemp(join(tmpdir(),'pw-original-'))
 const cfg={...c,persona:'synthetic',model:{...c.model,id:'synthetic',base_url:'http://127.0.0.1:1',api_key_env:'PW_TEST_KEY'}}
 let ctx=await profile(root,cfg,async()=>({}))
 try{
  const gif=Buffer.from('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7','base64')
  const ref=await saveOriginal(ctx,{data:gif,mediaType:'image/gif'},cfg)
  assert.deepEqual(Buffer.from((await ctx.attachments.readImage(ref)).data),gif)
  await ctx.fiber.dispose();ctx=await profile(root,cfg,async()=>({}))
  assert.deepEqual(Buffer.from((await ctx.attachments.readImage(ref)).data),gif)
 }finally{await ctx.fiber.dispose();await rm(root,{recursive:true,force:true})}
})

test('wire byte guard cannot be bypassed by equivalent uppercase scheme in configured URL',async()=>{
 const {createServer}=await import('node:http')
 const {installWire,wireStream}=await import('../plugins/limits.ts')
 let calls=0
 const server=createServer((_req,res)=>{calls++;res.end('synthetic')});await new Promise<void>(r=>server.listen(0,'127.0.0.1',r))
 try{
  const port=(server.address() as any).port;installWire()
  const config={model:{base_url:`HTTP://127.0.0.1:${port}/v1`},media:{request_body_bytes:10}}
  async function* next(){yield await fetch(`http://127.0.0.1:${port}/v1/responses`,{method:'POST',body:JSON.stringify({model:'synthetic',input:'body exceeds ten bytes'})})}
  await assert.rejects(async()=>{for await(const _ of wireStream({}, {messages:[],sessionId:'canonical-url'},next,config)){}},/model_request_body_bytes_exceeded/)
  assert.equal(calls,0)
 }finally{await new Promise<void>(r=>server.close(()=>r()))}
})
