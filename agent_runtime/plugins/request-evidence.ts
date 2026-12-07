/** 最终wire正文先落盘，索引确认后才允许fetch；不保存HTTP头或凭据。 */
import {createHash,randomUUID} from 'node:crypto'
import {mkdir,open,rename,unlink} from 'node:fs/promises'
import {dirname,join} from 'node:path'
import {gzipSync} from 'node:zlib'
export const digest=(s:string)=>createHash('sha256').update(s).digest('hex')
export async function persistBody(root:string,body:string){
 const hash=digest(body),dir=join(root,'requests',hash.slice(0,2)),path=join(dir,hash+'.json.gz')
 await mkdir(dir,{recursive:true,mode:0o700})
 const tmp=path+'.'+process.pid+'.'+randomUUID()+'.tmp'
 const file=await open(tmp,'wx',0o600)
 try{await file.writeFile(gzipSync(Buffer.from(body)));await file.sync()}finally{await file.close()}
 try{await rename(tmp,path);const folder=await open(dir,'r');try{await folder.sync()}finally{await folder.close()}}catch(error){await unlink(tmp).catch(()=>{});throw error}
 return {hash,bytes:Buffer.byteLength(body)}
}
export function evidence(root:string,session:string,operation:string,domain:any,metadata:any){
 let attempt=0,current:string|null=null,sent=0
 return {
  async before(body:string){
   if(current)await domain(session,'request_evidence',{phase:'end',completed:false},current)
   current=operation+':'+(++attempt);sent=0
   const artifact=await persistBody(root,body)
   await domain(session,'request_evidence',{phase:'prepared',...artifact,...metadata,attempt},current)
   await domain(session,'request_evidence',{phase:'sending'},current)
  },
  async end(data:any){if(!current)return
   const {output,...rest}=data
   if(typeof output==='string')while(sent<output.length){
    let end=Math.min(sent+16000,output.length)
    // UTF16游标仍按code unit；分片不可拆开代理对，流中尾部高代理等待下一次增量。
    const last=output.charCodeAt(end-1)
    if(last>=0xd800&&last<=0xdbff)end--
    if(end===sent){if(!data.streaming)throw Error('incomplete_output_unicode');break}
    const part=output.slice(sent,end)
    if(/[\uD800-\uDFFF]/u.test(part))throw Error('invalid_output_unicode')
    await domain(session,'request_evidence',{phase:'end',streaming:true,output_append:part,output_offset:sent},current);sent=end
   }
   await domain(session,'request_evidence',{phase:'end',...rest},current)
  },
 }
}
