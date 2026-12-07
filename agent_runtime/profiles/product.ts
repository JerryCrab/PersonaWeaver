/** 生产允许清单：固定产品人格、原生持久化、工具循环、Responses 与本地原图。 */
import { Context } from '@deepseek-ai/cordis'
import LlmRuntime from '@deepseek-ai/dsh-llm'
import SessionStore from '@deepseek-ai/dsh-session'
import SessionProjection from '@deepseek-ai/dsh-session-projection'
import SystemPrompt from '@deepseek-ai/dsh-system-prompt'
import Tools from '@deepseek-ai/dsh-tools'
import * as NativeTools from '@deepseek-ai/dsh-tool-registry-native'
import Agents from '@deepseek-ai/dsh-agent'
import AgentLoop from '@deepseek-ai/dsh-agent-loop'
import TokenMeter from '@deepseek-ai/dsh-token-meter'
import * as Persistence from '@deepseek-ai/dsh-session-persistence-jsonl'
import * as PiAi from '@deepseek-ai/dsh-llm-pi-ai'
import Attachment from '@deepseek-ai/dsh-attachment-local'
import Fs from '@deepseek-ai/dsh-fs-local'
import {installWire} from '../plugins/limits.ts'
import * as Product from '../plugins/product.ts'
export async function profile(root:string, config:any, call:Product.DomainCall) {
 installWire()
 const ctx=new Context()
 await ctx.plugin(LlmRuntime)
 await ctx.plugin(SessionStore)
 await ctx.plugin(SessionProjection)
 await ctx.plugin(SystemPrompt,{includeHarnessIdentity:false,includeRuntimeContext:false,personaPrefix:config.persona})
 await ctx.plugin(Tools);await ctx.plugin(NativeTools);await ctx.plugin(Agents);await ctx.plugin(TokenMeter)
 await ctx.plugin(Persistence,{root:root+'/sessions',compression:'none'})
 await ctx.plugin(Fs);await ctx.plugin(Attachment,{dshHome:root})
 await ctx.plugin(Product,{call})
 const m=config.model
 await ctx.plugin(PiAi,{providers:{product:{api:m.protocol??'openai-responses',baseURL:m.base_url,apiKeyEnv:m.api_key_env,
  streamIdleTimeoutMs:(config.execution?.stream_idle_seconds??300)*1000,timeoutMs:((Math.max(config.execution?.chat_deadline_seconds??600,config.execution?.extract_deadline_seconds??1800,config.execution?.summary_deadline_seconds??1800))+60)*1000,
  maxRequestImageBytes:512*1024*1024,maxRequestImages:600,requestImageBudgetCount:1,requestImageMaxBytes:32*1024*1024,requestImageMaxDimension:8192,requestImagePixelBudget:8192*8192,
  retryPolicy:{mode:'normal',maxRetries:0},models:[{id:m.id,input:['text','image'],contextWindow:m.context_window,maxTokens:m.max_output_tokens??393216}]}}})
 await ctx.plugin(AgentLoop,{agents:[]})
 return ctx
}
