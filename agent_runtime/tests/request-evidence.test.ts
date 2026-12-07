import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {evidence} from '../plugins/request-evidence.ts'

test('evidence preserves code points, pending high surrogate and UTF16 receipt retry',async()=>{
 const root=await mkdtemp(join(tmpdir(),'pw-evidence-'))
 try{
  const original='a'.repeat(15999)+'😀'+'b'.repeat(15999)+'🧑‍💻结束'
  let stored='',lost=false;const parts:any[]=[]
  const writer=evidence(root,'session','operation',async(_s:any,_m:any,args:any)=>{
   if(args.output_append!==undefined){
    const part=args.output_append as string;assert.equal(Buffer.from(part).toString('utf8'),part);assert.ok(part.length<=16000)
    parts.push(args)
    if(args.output_offset===stored.length)stored+=part
    else assert.equal(stored.slice(args.output_offset,args.output_offset+part.length),part)
    if(!lost){lost=true;throw Error('lost receipt after persist')}
   }
  },{})
  await writer.before('{"input":[]}')
  await assert.rejects(writer.end({output:original.slice(0,16000),streaming:true}),/lost receipt/)
  await writer.end({output:original.slice(0,16000),streaming:true})
  assert.equal(stored,'a'.repeat(15999)) // 半代理留到下个增量，不能落盘也不能丢弃
  await writer.end({output:original,streaming:true})
  await writer.end({output:original,completed:true})
  assert.equal(stored,original);assert.equal(parts[0].output_offset,parts[1].output_offset)
  assert.ok(parts.some(p=>p.output_append.startsWith('😀')))
 }finally{await rm(root,{recursive:true,force:true})}
})
test('terminal lone surrogate is rejected explicitly without replacement',async()=>{
 const root=await mkdtemp(join(tmpdir(),'pw-evidence-'))
 try{
  const writer=evidence(root,'session','operation',async()=>{},{});await writer.before('{}')
  await assert.rejects(writer.end({output:'a\ud83d',completed:true}),/incomplete_output_unicode/)
 }finally{await rm(root,{recursive:true,force:true})}
})
