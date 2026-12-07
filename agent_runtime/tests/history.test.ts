import test from 'node:test'
import assert from 'node:assert/strict'
import {Session,SessionId} from '@deepseek-ai/dsh-session'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
import {effective,history} from '../plugins/history.ts'

test('history pure surface equals native derivation, fixed prefix pages and read-only handles',async()=>{
 const session=Session.create(SessionId('history-fixture'))
 for(let i=0;i<45;i++)session.append('user/message',createUserMessage({content:[{type:'text',text:'synthetic '+i}],source:{kind:'user'}}),{surfaceOp:'append'})
 const all=session.snapshotEvents(),before=JSON.stringify(all)
 assert.deepEqual(effective(all).items.map(x=>x.message),session.deriveMessages())
 let closes=0
 const ctx:any={sessions:{messageProjections:[]},sessionPersistence:{stat:async()=>true,open:async(_id:any,mode:any)=>{
  assert.equal(mode,'read');return {read:async()=>({events:all}),header:{},inheritedEventCount:0,close:async()=>{closes++}}
 }}}
 const first:any=await history(ctx,{session:'history-fixture',limit:20},session)
 assert.equal(first.context.consistency,'live_matches_committed');assert.equal(first.context.header,null)
 const seen=[...first.context.items];let offset=first.context.next
 while(offset!==null){const page:any=await history(ctx,{session:'history-fixture',limit:20,boundary:first.boundary,context_offset:offset},session);seen.push(...page.context.items);offset=page.context.next}
 assert.deepEqual(seen.map(x=>x.message),session.deriveMessages());assert.equal(new Set(seen.map(x=>x.seq)).size,45)
 assert.equal(JSON.stringify(session.snapshotEvents()),before);assert.equal(closes,3)
 session.append('user/message',createUserMessage({content:[{type:'text',text:'later'}],source:{kind:'user'}}),{surfaceOp:'append'})
 const old:any=await history(ctx,{session:'history-fixture',boundary:first.boundary},session)
 assert.equal(old.context.consistency,'live_differs_from_boundary');assert.equal(old.context.total,45)
 await assert.rejects(history(ctx,{session:'history-fixture',context_offset:46}),/invalid_context_cursor/)
})


test('authorized original preview returns native image ref MIME and closes read handle',async()=>{
 let closed=false
 const ctx:any={sessionPersistence:{stat:async()=>true,open:async()=>({read:async()=>({events:[{seq:0,type:'user/message',data:{content:[{type:'image',attachment:{attachmentId:'synthetic'}}]}}]}),close:async()=>{closed=true}})},attachments:{readImage:async()=>({ref:{mediaType:'image/png'},data:Buffer.from('synthetic')})}}
 const result:any=await history(ctx,{session:'image',attachment_seq:0})
 assert.equal(result.mime,'image/png');assert.equal(result.data,Buffer.from('synthetic').toString('base64'));assert.ok(closed)
 await assert.rejects(history(ctx,{session:'image',attachment_seq:0,boundary:0}),/not_found/)
})
