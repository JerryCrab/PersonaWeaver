import test from 'node:test'
import assert from 'node:assert/strict'
import {chatPayload,chatSource,chatSequence} from '../plugins/context-payload.ts'
const unpack=(v:any)=>v.map((p:any)=>p.type==='image'?p:JSON.parse(p.text))
test('chat whitelist strips ownership not natural text, uses each ordered segment once',()=>{
 const common={bot_id:'bot',scope_type:'group',scope_id:'scope',sender_id:'sender',sender_name:'name',message_id:'m',timestamp:'time',text:'repeatedrepeated',secret:'not-visible'}
 const parts=unpack(chatPayload({...common,mentions:['bot'],reply_to:'ref',reply_snapshot:{platform_message_id:'ref',plain_text:'quoted',sender_id:'quoted-person',bot_id:'hidden'},segments:[{type:'text',data:{text:'repeated'}},{type:'image',inline:'AA==',mime:'image/png'},{type:'text',text:'repeated'},{type:'at',data:{qq:'bot'}},{type:'reply',data:{id:'ref'}}]},'auto'))
 assert.deepEqual(parts.map((p:any)=>p.kind??p.type),['group','chat_text','image','chat_text','chat_mention','chat_reply'])
 assert.equal(parts[1].data.text,parts[3].data.text);assert.equal(parts[4].data.id,'bot')
 assert.deepEqual(parts[0].data,{sender_id:'sender',sender_name:'name',message_id:'m',timestamp:'time',reply_snapshot:{platform_message_id:'ref',sender_id:'quoted-person',plain_text:'quoted'}})
 assert.deepEqual(parts[0].control,{reply_policy:'auto'})
 assert.ok(!JSON.stringify(parts).includes('not-visible'))
 const natural=unpack(chatPayload({...common,text:'bot scope bot_id scope_id scope_type',segments:[]},'forbid'))
 assert.equal(natural[1].data.text,'bot scope bot_id scope_id scope_type')
 const source=chatSource(13);assert.equal(chatSequence({type:'user/message',data:{source}}),13);assert.equal(chatSequence({type:'user/message',data:{source:{kind:'user'}}}),undefined)
})
test('text fallback, empty and image-only inputs have explicit deterministic ordering',()=>{
 for(const segments of [undefined,[]])assert.equal(unpack(chatPayload({text:'fallback',segments},'auto'))[1].data.text,'fallback')
 const image={type:'image',inline:'AA==',mime:'image/png'}
 assert.deepEqual(unpack(chatPayload({segments:[image,image],text:''},'auto')).map((p:any)=>p.kind??p.type),['group','image','image'])
 const fallback=unpack(chatPayload({segments:[image],text:'caption'},'auto'));assert.equal(fallback[0].data.text_placement,'aggregate_fallback_after_segments_order_unknown');assert.equal(fallback[2].data.text,'caption')
 assert.equal(unpack(chatPayload({segments:[{type:'text',data:{text:''}}],text:'stale aggregate'},'auto')).length,2)
 assert.deepEqual(unpack(chatPayload({mentions:['bot'],reply_to:'id',segments:[]},'auto'))[0].data,{mentions:['bot'],reply_to:'id'})
 assert.throws(()=>chatPayload({segments:[{type:'image',data:{file:'unprepared'}}]},'auto'),/chat_original_image_required/)
})
