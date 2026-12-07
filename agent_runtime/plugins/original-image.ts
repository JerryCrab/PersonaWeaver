/** 产品原图接线：复用上游完整解码校验/原子内容寻址存储，跳过归一化变换。 */
import {createHash} from 'node:crypto'
import {commitPreparedImageFile} from '@deepseek-ai/dsh-attachment-local'
import {detectImage} from '@deepseek-ai/dsh-attachment-local/src/image.ts'
export async function saveOriginal(ctx:any,input:any,config:any){
 const data=Buffer.from(input.data)
 if(data.length>Math.min(config.media?.single_image_bytes??33554432,33554432))throw Error('original_image_byte_budget_exceeded')
 const meta=await detectImage(data,{maxPixels:8192*8192,maxDimension:8192})
 if(meta.mediaType!==input.mediaType)throw Error('image_type_mismatch')
 const ref:any={attachmentId:'sha256:'+createHash('sha256').update(data).digest('hex'),mediaType:meta.mediaType,width:meta.width,height:meta.height,bytes:data.length,name:'input-image'}
 return commitPreparedImageFile(ctx.attachments.root,{data,ref})
}
