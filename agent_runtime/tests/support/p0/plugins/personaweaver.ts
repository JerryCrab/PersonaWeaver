/** P0 外置插件。权限绑定来自协调器，不来自聊天正文或工具参数。 */
import { readFileSync } from 'node:fs'
import { createUserMessage, createDeveloperMessage } from '@deepseek-ai/dsh-llm'
import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
export const schemas = JSON.parse(readFileSync(new URL('../contracts/tools.json', import.meta.url), 'utf8'))
export const name = 'personaweaver-p0'
export const inject = ['agents', 'tools']
export type Binding = {role:'main'|'extract', phase?:string, policy:'auto'|'require'|'forbid'}
export type DomainCall = (session:string, method:string, args:any, operation:string, signal?:AbortSignal)=>Promise<any>
export const bindings = new Map<string,Binding>()
export const pendingJobs = new Map<string,any[]>()

export function guard(agent:Agent, binding:Binding) {
  bindings.set(agent.id, binding)
  // 每个新 Agent（包括 fork 子）必须独立安装 guard；缺少绑定时拒绝执行。
  return agent.ctx.tools.guard(exec => {
    if (exec.agent?.id !== agent.id) return 'unbound agent'
    if (exec.name === 'send_group_message' && (binding.role !== 'main' || binding.policy === 'forbid')) return 'send denied'
    if (exec.name === 'apply_memory' && (binding.role !== 'extract' || (exec.arguments as any).kind !== binding.phase)) return 'write denied'
    if (exec.name === 'request_memory_update' && binding.role !== 'main') return 'job denied'
  })
}
export function envelope(kind:string, data:unknown) {
  return createUserMessage({source:{kind:'user'}, content:[{type:'text',text:JSON.stringify({kind,data})}]})
}
export function apply(ctx:Context, config:{call:DomainCall}) {
  ctx.on('agent/disposed',({agent})=>{bindings.delete(agent.id);pendingJobs.delete(agent.id)})
  ctx.tools.guard(exec => bindings.has(exec.agent?.id ?? '') ? undefined : 'missing coordinator binding')
  for(const schema of schemas) ctx.tools.register({...schema,
    output:{schema:{type:'object',additionalProperties:true}, render:(_args:any,value:any)=>[{type:'text',text:JSON.stringify(value)}]},
    async execute(args:any,exec:any) {
      const result=await config.call(exec.agent.id,schema.name,args,`${exec.agent.id}:${exec.callId}`,exec.signal)
      if(schema.name==='request_memory_update') {
        const queue=pendingJobs.get(exec.agent.id) ?? []
        queue.push({...result,...args}); pendingJobs.set(exec.agent.id,queue)
      }
      return result
    }
  })
  ctx.on('agent/pre-step',async ({agent,messages,signal},next)=>{
    if (!messages.length || bindings.get(agent.id)?.role !== 'main') return next()
    const result=await config.call(agent.id,'read_memory',{},`${agent.id}:recall:${messages.map(m=>m.id).join(':')}`,signal)
    // 同一 pre-step 接纳批次确保记忆先于消息；不异步 inject 竞态排序。
    const memory=result.memories ?? []
    if(memory.length) messages.unshift(...memory.map((record:any)=>envelope('memory',record)))
    return next()
  })
}
export function retireMemory(ctx:Context, agent:Agent, seq:any) {
  const target=agent.session.snapshotEvents().find(event=>event.seq===seq)
  const block=target?.type==='user/message' ? target.data.content[0] : undefined
  let isMemory=false
  if(block?.type==='text') {
    try {isMemory=JSON.parse(block.text).kind==='memory'} catch {isMemory=false}
  }
  if(!isMemory)throw Error('retirement requires an isolated memory node')
  // 锁定版本的 pre-step 尚未开放 step，session/event 禁止重入 append。
  // P0 使用仍可用但已 deprecated 的 request hook；升级前必须重验替代扩展点。
  const stop=ctx.on('agent/request',async (payload,next)=>{
    if(payload.agent.id!==agent.id) return next()
    stop()
    agent.session.append('developer/message',{turn:payload.turn,step:payload.step,message:createDeveloperMessage({source:{kind:'personaweaver-retirement'} as any,content:[]})},
      {surfaceOp:{op:'replace',startSeq:seq,endSeq:seq},sourceEventSeqs:[seq]})
    return next()
  })
  return stop
}
export function httpDomain(url:string, token:string):DomainCall {
  return async(session,method,args,operation_id,signal)=>{
    const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${token}`},
      body:JSON.stringify({version:1,session,method,args,operation_id}),signal:signal ? AbortSignal.any([signal,AbortSignal.timeout(10000)]) : AbortSignal.timeout(10000)})
    if(!response.ok) throw Error(`domain HTTP ${response.status}`)
    const data=await response.json() as any
    if(!data.ok) throw Error(`domain ${data.error}`)
    return data.result
  }
}
