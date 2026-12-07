import test from 'node:test'
import assert from 'node:assert/strict'
import {checkedBody,tokenLimit,reserved,output,MiB} from '../plugins/limits.ts'
const c={model:{context_window:1048576,max_tokens:8192},rotation:{target_tokens:262144,hard_percent:90,reserve_tokens:8192},execution:{extract_output_tokens:32768,summary_output_tokens:16384}}
test('shared target, reserve, and staged output include reasoning allocation',()=>{
 assert.equal(tokenLimit(c),235929);assert.equal(reserved(c),40960)
 assert.equal(output(c,{role:'main'}),8192);assert.equal(output(c,{role:'extract',phase:'profile'}),32768);assert.equal(output(c,{role:'extract',phase:'summary'}),16384)
})
test('actual JSON UTF8 exact boundary includes text tools and base64 padding; never silently offloads',()=>{
 for(const n of [1,2,3,4,16*MiB]){
  const original='data:image/png;base64,'+Buffer.alloc(n).toString('base64')
  const make=()=>({input:[{role:'user',content:[{type:'input_image',image_url:'transformed'},{type:'input_text',text:'汉字😀'}]}],tools:[{description:'tool text'}]})
  const text=checkedBody(make(),[original],48*MiB),length=Buffer.byteLength(text)
  assert.equal(checkedBody(make(),[original],length),text)
  assert.throws(()=>checkedBody(make(),[original],length-1),/body_bytes_exceeded/)
  assert.match(text,/original/)
 }
 assert.throws(()=>checkedBody({input:[{type:'input_text',text:'image omitted'}]},['data:image/png;base64,AA=='],40*MiB),/wire_mismatch/)
 assert.throws(()=>checkedBody({input:[{type:'input_image',file_id:'not-allowed'}]},['abc'],40*MiB),/wire_mismatch/)
 assert.throws(()=>checkedBody({input:'X'.repeat(48*MiB)},[],64*MiB),/body_bytes_exceeded/)
})
test('multiple historical images add independently and text can exhaust body alone',()=>{
 const images=Array.from({length:3},()=> 'data:image/png;base64,'+Buffer.alloc(1024).toString('base64'))
 const make=()=>({input:images.map(()=>({role:'user',content:[{type:'input_image',image_url:'old'}]}))})
 const size=Buffer.byteLength(checkedBody(make(),images,MiB))
 assert.throws(()=>checkedBody(make(),images,size-1),/body_bytes_exceeded/)
 assert.throws(()=>checkedBody({input:'汉'.repeat(MiB)},[],MiB),/body_bytes_exceeded/)
})
