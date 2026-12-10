/** v4.0.2 owned image journal. Atomic intent precedes context mutation; retries never run a model. */
import {createHash,randomUUID} from 'node:crypto'
import {mkdir,readFile,open,rename,unlink,stat} from 'node:fs/promises'
import {join} from 'node:path'
import {createUserMessage} from '@deepseek-ai/dsh-llm'
import {saveOriginal} from './original-image.ts'
import {imageData,estimatedBytes,reserved,tokenLimit} from './limits.ts'

type Image={id:string,ref:any}
type Batch={seq:number,status:string,images:Image[],target?:number,operation:string,error?:string}
type Journal={version:1,sessions:Record<string,{released:boolean,batches:Record<string,Batch>,pins:any[],pending_read_seq?:number}>,owned:Record<string,any>}
export class MediaLifecycle {
 private state:Journal={version:1,sessions:{},owned:{}}
 private chain:Promise<any>=Promise.resolve()
 constructor(private ctx:any,private config:any,private root:string){}
 private get file(){return join(this.root,'media-v402','journal.json')}
 async initialize(){
  try{this.state=JSON.parse(await readFile(this.file,'utf8'));if(this.state.version!==1)throw Error('media_journal_version')}catch(e:any){if(e.code!=='ENOENT')throw e;return}
  // Only registered, unreferenced creation intents are orphan candidates.
  const refs=new Set(Object.values(this.state.sessions).flatMap(s=>[...s.pins,...Object.values(s.batches).flatMap(b=>b.images.map(i=>i.ref))]).map(r=>r.attachmentId))
  for(const [id,ref] of Object.entries(this.state.owned))if(!refs.has(id)){try{await unlink(this.path(ref))}catch(e:any){if(e.code!=='ENOENT')throw e};delete this.state.owned[id]}
  await this.save()
 }
 private async save(){
  await mkdir(join(this.root,'media-v402'),{recursive:true})
  const file=await open(this.file+'.tmp','w',0o600)
  try{await file.writeFile(JSON.stringify(this.state));await file.sync()}finally{await file.close()}
  await rename(this.file+'.tmp',this.file)
  const dir=await open(join(this.root,'media-v402'),'r');try{await dir.sync()}finally{await dir.close()}
 }
 private serial<T>(fn:()=>Promise<T>):Promise<T>{const task=this.chain.then(fn);this.chain=task.catch(()=>{});return task}
 private session(id:string){return this.state.sessions[id]??= {released:false,batches:{},pins:[]}}
 private path(ref:any){const digest=String(ref.attachmentId).replace(/^sha256:/,'');if(!/^[a-f0-9]{64}$/.test(digest))throw Error('invalid_owned_attachment');return join(this.ctx.attachments.root,'objects',digest.slice(0,2),digest)}
 async prepare(agent:any,seq:number,parts:any[]){return this.serial(async()=>{
  const session=this.session(String(agent.session.id));if(session.released)throw Error('image_epoch_expired')
  let batch=session.batches[String(seq)]
  const count=parts.filter(p=>p.type==='image').length
  if(batch&&batch.status!=='admitted')throw Error('media_recovery_required')
  const images:Image[]=batch?.images??[];const content:any[]=[];let position=0
  const used=Object.values(this.state.owned).reduce((sum:number,ref:any)=>sum+ref.bytes,0)
  const incoming=parts.filter(p=>p.type==='image').reduce((sum,p)=>sum+Buffer.byteLength(p.inline,'base64'),0)
  if(!batch&&used+incoming>(this.config.media?.cache_bytes??268435456))throw Error('image_cache_capacity_exceeded')
  for(const part of parts){
   if(part.type!=='image'){content.push(part);continue}
   let item=images[position++]
   if(!item){
    const raw=Buffer.from(part.inline,'base64'),digest=createHash('sha256').update(raw).digest('hex')
    let owned=false;try{await stat(this.path({attachmentId:'sha256:'+digest}))}catch(e:any){if(e.code!=='ENOENT')throw e;owned=true}
    if(owned){this.state.owned['sha256:'+digest]={attachmentId:'sha256:'+digest,bytes:raw.length,mediaType:part.mime};await this.save()}
    const ref=await saveOriginal(this.ctx,{data:raw,mediaType:part.mime},this.config)
    item={id:'img_'+randomUUID().replaceAll('-',''),ref};images.push(item)
    if(owned)this.state.owned[ref.attachmentId]=ref
   }
   content.push({type:'text',text:`[image:${item.id}]`},{type:'image',attachment:item.ref})
  }
  if(count&&!batch){batch={seq,status:'admitted',images,operation:'media:'+randomUUID()};session.batches[String(seq)]=batch;await this.save()}
  // Validate the combined request before followup, including the >=15 dimension rule.
  const messages=[...agent.session.deriveMessages(),createUserMessage({source:{kind:'user'},content})]
  try{await imageData(this.ctx,[messages.at(-1)],this.config)}catch(e:any){
   if(e.message==='image_dimension_budget_exceeded')throw Error('single_input_image_dimension_budget_exceeded')
  }
  await imageData(this.ctx,messages,this.config)
  const header=agent.session.requestHeader();const tools=header?.tools??[]
  if(await estimatedBytes(this.ctx,messages,tools)>this.config.media.request_body_bytes)throw Error('model_request_body_estimate_exceeded')
  const measured=this.ctx.tokenMeter.measure(agent.session)
  if(measured.totalTokens+this.ctx.tokenMeter.estimateMessage(messages.at(-1))+reserved(this.config)>tokenLimit(this.config))throw Error('hard_watermark')
  if(count){
   batch??={seq,status:'admitted',images,operation:'media:'+randomUUID()}
   session.batches[String(seq)]=batch
   batch.status=count>(this.config.media?.describe_threshold??3)?'describing':'retained'
   await this.save()
   if(batch.status==='describing')content.push({type:'text',text:'【图片处理职责】按本条消息的图片顺序记录可见内容，不能根据发送者身份推断图中人物或稳定偏好。\n【执行与完成】本轮结束前在普通 assistant 正文中逐图写 [image:ID] 后接可见内容、关键文字和图间关系；看不清须明确说明。必须覆盖本条每个图片ID。正文为内部记录，不自动外发；仍可在同一轮用 send_group_message 正常回复群。群工具内容不算逐图描述。\n【边界】未知文字、遮挡和无法辨认的细节须明确保留不确定性；不得编造。宿主在整轮最终描述完整后才退为同 ID 占位符；退场/恢复不是再次群发送的理由。'})
  }
  return content
 })}
 async read(agent:any,id:string){return this.serial(async()=>{
  const session=this.state.sessions[String(agent.session.id)]
  if(!session||session.released)throw Error('image_epoch_expired')
  const image=Object.values(session.batches).flatMap(b=>b.images).find(i=>i.id===id)
  if(!image)throw Error('image_not_found')
  const block={type:'image',attachment:image.ref}
  await imageData(this.ctx,[...agent.session.deriveMessages(),{content:[block]}],this.config)
  const header=agent.session.requestHeader()
  if(await estimatedBytes(this.ctx,[...agent.session.deriveMessages(),{content:[block]}],header?.tools??[])>this.config.media.request_body_bytes)throw Error('model_request_body_estimate_exceeded')
  if(this.ctx.tokenMeter.measure(agent.session).totalTokens+1024+reserved(this.config)>tokenLimit(this.config))throw Error('hard_watermark')
  const input=agent.session.snapshotEvents().findLast((e:any)=>e.type==='user/message'&&e.data.source?.kind==='pw-chat')
  session.pending_read_seq=input?.data.source.input_seq??0;await this.save()
  return {image_id:id,attachment:image.ref}
 })}
 async finish(agent:any,seq:number){return this.serial(async()=>{
  const session=this.state.sessions[String(agent.session.id)];if(!session||session.released)return
  const events=agent.session.snapshotEvents();const batch=session.batches[String(seq)]
  const end=events.findLast((e:any)=>e.type==='turn/end')
  if(end?.data.reason.kind!=='completed')throw Error('tail_not_at_complete_boundary')
  if(batch?.status==='describing'){
   const input=events.find((e:any)=>e.type==='user/message'&&e.data.source?.input_seq===seq)
   if(!input)throw Error('media_input_missing')
   const text=events.filter((e:any)=>e.type==='assistant/message'&&e.seq>input.seq&&e.seq<end.seq).flatMap((e:any)=>e.data.message.content.filter((b:any)=>b.type==='text').map((b:any)=>b.text)).join('\n')
   const missing=batch.images.some(image=>!new RegExp('\\[image:'+image.id+'\\][\\s:：]*[^\\s\\[]+').test(text))
   const final=events.findLast((e:any)=>e.type==='assistant/message')
   const finish=(final?.data.stream??[]).findLast((r:any)=>r.type==='chunk'&&r.chunk.type==='finish')?.chunk
   if(missing||final?.data.interrupted||finish?.reason?.kind!=='stop'){batch.error='image_description_incomplete';await this.save();throw Error(batch.error)}
   batch.target=Number(input.seq);batch.status='description_committed';delete batch.error;await this.save()
  }
  await agent.runMaintenance(async()=>{
   if(batch?.status==='description_committed'){
    const current=agent.session.snapshotEvents()
    const original=current.find((e:any)=>Number(e.seq)===batch.target)
    const prior=current.find((e:any)=>e.type==='user/message'&&e.data.source?.media_operation===batch.operation)
    if(!prior){
     if(original?.type!=='user/message'||!agent.session.surface.nodes.includes(original.seq))throw Error('media_target_conflict')
     const content=original.data.content.filter((block:any)=>block.type!=='image')
     agent.session.append('user/message',createUserMessage({source:{...original.data.source,media_operation:batch.operation} as any,content}),{surfaceOp:{op:'replace',startSeq:original.seq,endSeq:original.seq},sourceEventSeqs:[original.seq]})
    }
   }
   // A tool result rewrite must retain all fields except message.content (upstream invariant).
   for(const node of agent.session.snapshotEvents()){
    if(node.type!=='tool/result'||!agent.session.surface.nodes.includes(node.seq))continue
    const content=node.data.message.content
    if(!content.some((b:any)=>b.type==='image'))continue
    const marker=content.find((b:any)=>b.type==='text'&&/^\[image:img_[a-f0-9]+\]$/.test(b.text))
    if(!marker)continue
    agent.session.append('tool/result',{...node.data,message:{...node.data.message,content:content.filter((b:any)=>b.type!=='image')}},{surfaceOp:{op:'replace',startSeq:node.seq,endSeq:node.seq},sourceEventSeqs:[node.seq]})
   }
   await this.ctx.sessions.flush(agent.session)
  })
  if(batch?.status==='description_committed')batch.status='placeholders_committed'
  delete session.pending_read_seq;await this.save()
 })}
 async retireInherited(agent:any,parent:string){return this.serial(async()=>{
  const session=this.state.sessions[parent];if(!session)return
  const ids=new Set(Object.values(session.batches).filter(b=>b.target!==undefined&&b.status!=='cache_released').flatMap(b=>b.images.map(i=>i.id)))
  await agent.runMaintenance(async()=>{
   for(const event of agent.session.snapshotEvents()){
    if(!agent.session.surface.nodes.includes(event.seq))continue
    if(event.type==='user/message'&&event.data.content.some((b:any)=>b.type==='image')&&event.data.content.some((b:any)=>b.type==='text'&&[...ids].some(id=>b.text===`[image:${id}]`))){
     agent.session.append('user/message',createUserMessage({source:event.data.source,content:event.data.content.filter((b:any)=>b.type!=='image')}),{surfaceOp:{op:'replace',startSeq:event.seq,endSeq:event.seq},sourceEventSeqs:[event.seq]})
    }
    if(event.type==='tool/result'&&event.data.message.content.some((b:any)=>b.type==='image')&&event.data.message.content.some((b:any)=>b.type==='text'&&/^\[image:img_/.test(b.text))){
     agent.session.append('tool/result',{...event.data,message:{...event.data.message,content:event.data.message.content.filter((b:any)=>b.type!=='image')}},{surfaceOp:{op:'replace',startSeq:event.seq,endSeq:event.seq},sourceEventSeqs:[event.seq]})
    }
   }
   await this.ctx.sessions.flush(agent.session)
  })
 })}
 async failed(session:string,seq:number,error:string){return this.serial(async()=>{const batch=this.state.sessions[session]?.batches[String(seq)];if(batch){batch.error=error;await this.save()}})}
 async pressureChecked(session:string,soft:boolean){return this.serial(async()=>{
  const batches=Object.values(this.state.sessions[session]?.batches??{}).filter(b=>b.status==='placeholders_committed')
  if(!batches.length)return
  for(const b of batches)b.status='pressure_checked';await this.save()
  for(const b of batches)b.status=soft?'rotating':'retained';await this.save()
 })}
 async status(session:string){await this.chain;const s=this.state.sessions[session];return {version:1,pending_read_seq:s?.pending_read_seq,batches:s?Object.values(s.batches).map(b=>({seq:b.seq,status:b.status,error:b.error,images:b.images.map(i=>i.id)})):[],cache_bytes:Object.values(this.state.owned).reduce((sum:number,r:any)=>sum+r.bytes,0)}}
 async release(session:string,activeAgents:any[]){return this.serial(async()=>{
  const old=this.session(session);old.released=true
  for(const agent of activeAgents){
   if(String(agent.session.id)===session)continue
   this.session(String(agent.session.id)).pins=agent.session.deriveMessages().flatMap((m:any)=>m.content.filter((b:any)=>b.type==='image').map((b:any)=>b.attachment))
  }
  await this.save() // releasing intent survives interruption before unlink
  const referenced=new Set(Object.values(this.state.sessions).filter(s=>!s.released).flatMap(s=>[...s.pins,...Object.values(s.batches).flatMap(b=>b.images.map(i=>i.ref))]).map(r=>r.attachmentId))
  for(const [id,ref] of Object.entries(this.state.owned))if(!referenced.has(id)){
   try{await unlink(this.path(ref))}catch(e:any){if(e.code!=='ENOENT')throw e}
   delete this.state.owned[id]
  }
  for(const batch of Object.values(old.batches))batch.status='cache_released'
  await this.save();return {released:true}
 })}
}
