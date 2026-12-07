import { LlmAdapter } from '@deepseek-ai/dsh-llm'
export function response(text:string) {return [
  {type:'block-start',index:0,blockType:'text'},
  {type:'text-delta',index:0,text},
  {type:'block-end',index:0,block:{type:'text',text}},
  {type:'usage',usage:{inputTokens:20,outputTokens:5}},
  {type:'finish',reason:{kind:'stop'}}
]}
export function tool(id:string,name:string,args:object) {const argumentsJson=JSON.stringify(args); return [
  {type:'block-start',index:0,blockType:'tool-call'},
  {type:'tool-call-delta',index:0,id,name,argumentsDelta:argumentsJson},
  {type:'block-end',index:0,block:{type:'tool-call',id,name,arguments:argumentsJson}},
  {type:'finish',reason:{kind:'tool-calls'}}
]}
export class Mock extends LlmAdapter {
  requests:any[]=[]
  constructor(public script:any[]){super()}
  async resolveModel(provider:string,model:string){return {provider,id:model,name:model,contextWindow:32000}}
  async *stream(options:any):AsyncIterable<any>{
    this.requests.push(structuredClone({...options,signal:undefined}))
    const next=this.script.shift()
    if(!next) throw Error('mock exhausted')
    const chunks=typeof next ==='function' ? await next(options) : next
    yield* chunks
  }
}
