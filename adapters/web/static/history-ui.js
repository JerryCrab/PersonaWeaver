import {displayTime,displayField} from './time-display.js';
import {requestPanel} from './request-ui.js';
import {el,api,safe} from './api.js';
import {scopeSelector} from './scope-ui.js';
const json=value=>el('pre',{text:JSON.stringify(value,null,2)});
const detail=value=>el('details',{},el('summary',{text:'高级：原始 JSON'}),json(value));
const types={'agent/inbox/spliced':'输入调度','system/message':'系统提示 / 人格','developer/message':'开发者提示','user/message':'输入 / 注入信息','assistant/message':'内部输出（非群发送）','tool/call':'工具调用','tool/result':'工具结果','request/header':'模型请求配置','turn/start':'轮次开始','turn/end':'轮次结束','step/start':'步骤开始','step/end':'步骤结束','maintenance/start':'维护开始','maintenance/end':'维护结束','surface/replace':'上下文替换 / 退场','session/end-seed':'继承历史边界','request/context':'请求上下文快照','assistant/attempt':'模型执行尝试','model/selection':'模型选择','llm/retry':'模型重试','llm/retry-started':'模型重试开始','compaction/start':'压缩开始','compaction/end':'压缩结束','compaction/prune':'历史裁剪','compaction/summary':'历史总结'};
const roles={system:'系统',developer:'开发者',user:'用户 / 产品注入',assistant:'助手（内部）',tool:'工具'};
const kinds={chat_text:'聊天正文片段',chat_mention:'提及对象',chat_reply:'引用位置',chat_segment:'其他聊天片段','pw-chat':'聊天输入身份','pw-continuation':'续接身份',group:'聊天输入',private:'私聊输入',memory:'召回记忆',summary:'历史总结',persona:'人格',job_result:'任务完成通知',extraction_task:'记忆提取指令',continuation:'继续执行指令','pw-load':'记忆装载','pw-retirement':'记忆退场','pw-budget-stop':'预算停止'};
const states={complete:'已完成',completed:'已完成',running:'执行中',queued:'排队中',failed:'失败',unknown:'未确认',confirmed:'已确认',cancelled:'已取消',interrupted:'已中断',blocked:'已阻止',active:'有效',superseded:'已替换',retired:'已退场'};
const labels={text_placement:'兜底正文位置（原位置不可得）',timestamp:'消息时间',mentions:'提及对象',reply_to:'引用消息',reply_snapshot:'引用快照',plain_text:'引用正文',text:'正文',summary:'总结',content:'内容',kind:'类型',sender_id:'发送者 ID',sender_name:'发送者',message_id:'消息 ID',name:'名称',toolName:'工具名',callId:'调用 ID',toolCallId:'调用 ID',arguments:'参数',args:'参数',status:'状态',reason:'原因',result:'结果',error:'错误',operation_id:'操作 ID',delivery_id:'发送 ID',instance:'装载实例',category:'分类',entries:'条目',data:'信息',role:'角色',phase:'阶段',source:'来源',memory_id:'记忆 ID',type:'类型',turn:'轮次',step:'步骤',target:'目标',start:'起始位置',inserted:'插入的消息',model:'模型',provider:'模型服务',maxTokens:'输出预算',tools:'工具定义',config:'请求配置',header:'请求配置快照',bot_id:'机器人 ID',scope_id:'作用域 ID',scope_type:'作用域类型',control:'发送约束',reply_policy:'回复策略',input_seq:'输入序号'};
function readable(value,depth=0){
 if(value===null||value===undefined)return el('span',{text:'无'});
 if(typeof value==='string'){try{const parsed=JSON.parse(value);if(parsed&&typeof parsed==='object')return readable(parsed,depth+1)}catch{}}
 if(typeof value!=='object')return el('span',{class:'history-content',text:String(value)});
 if(depth>8)return json(value);
 const box=el('div',{class:'history-fields'});
 for(const [key,v] of Object.entries(value))box.append(el('div',{},el('strong',{text:(labels[key]||key)+'：'}),readable(key==='status'?(states[v]||v):displayField(key,v),depth+1)));
 return box;
}
function textBlock(text){
 try{const v=JSON.parse(text);if(v&&typeof v==='object')return el('section',{},v.kind?el('h4',{text:kinds[v.kind]||v.kind}):null,readable(v.data??v))}catch{}
 return el('p',{class:'history-content',text});
}
function messageBody(message){
 const box=el('div');
 for(const block of message?.content||[]){
  if(block.type==='text')box.append(textBlock(block.text));
  else if(block.type==='image')box.append(el('p',{text:'图片 · 原始附件见下方预览'}));
  else box.append(el('details',{},el('summary',{text:'内容块 · '+block.type}),readable(block)));
 }
 for(const call of message?.toolCalls||[])box.append(el('h4',{text:'工具调用 · '+(call.name||call.function?.name||'未记录名称')}),readable(call.arguments??call));
 return box;
}
function eventBody(event){
 const data=event.data||{};
 if(event.type==='agent/inbox/spliced')return el('div',{},el('p',{text:`将 ${data.inserted?.length??0} 条输入加入${data.target==='next-turn'?'下一轮':data.target||'处理队列'}。这是一条调度记录，实际接纳消息另有事件。`}),el('details',{},el('summary',{text:'调度消息内容'}),...(data.inserted||[]).map(messageBody)));
 if(event.type==='request/header')return el('div',{},el('p',{text:`本边界请求配置 · 模型 ${data.header?.config?.model||'未记录'} · 工具 ${data.header?.tools?.length||0} 项`}),el('details',{},el('summary',{text:'格式化请求配置与工具定义'}),readable(data.header)));
 if(event.type==='request/context'||event.type==='assistant/attempt')return el('div',{},el('p',{text:event.type==='request/context'?'记录此步骤请求使用的上下文位置。':'记录模型执行尝试；完整输出见助手消息事件。'}),el('details',{},el('summary',{text:'格式化事件内容'}),readable(data)));
 return readable(data);
}
export async function history(root,heading){
 root=heading('Session history');
 const selection=await scopeSelector('历史',{preferActive:true}),sessions=el('select',{'aria-label':'历史 session'}),status=el('p',{role:'status'}),context=el('section',{'aria-label':'有效上下文'}),events=el('section',{'aria-label':'全部事件'});
 const requests=requestPanel(),auxiliary=el('details',{},el('summary',{text:'辅助：当前有效上下文与全部原生事件'}),context,events);
 auxiliary.addEventListener('toggle',()=>{if(auxiliary.open)void load()});
 let generation=0,base,boundary,offset=0,contextOffset=0,latest;
 const pageSize=20;
 const alive=t=>generation===t&&root.isConnected;
 const buttons=[];
 const busy=value=>{root.setAttribute('aria-busy',String(value));for(const b of buttons)b.disabled=value;};
 function pagination(part,data){
  const current=part==='context'?contextOffset:offset,total=part==='context'?data.total:boundary;
  const back=el('button',{text:part==='context'?'上下文上一页':'事件上一页',disabled:current===0,onclick:()=>{if(part==='context')contextOffset=Math.max(0,current-pageSize);else offset=Math.max(0,current-pageSize);void load();}});
  const next=el('button',{text:part==='context'?'上下文下一页':'事件下一页',disabled:data.next==null,onclick:()=>{if(part==='context')contextOffset=data.next;else offset=data.next;void load();}});
  buttons.push(back,next);
  return el('div',{class:'history-pager'},back,el('span',{text:`${total?current+1:0}–${Math.min(current+pageSize,total||0)} / ${total||0} · 固定边界 ${boundary}`}),next);
 }
 async function images(card,value,seq,q,t){
  const refs=[];const walk=v=>{if(!v||typeof v!=='object')return;if(v.type==='image'&&v.attachment)refs.push(v.attachment);else Object.values(v).forEach(walk)};walk(value);
  for(let i=0;i<refs.length;i++){
   if(!alive(t))return;
   const caption=el('p',{text:'正在读取原图…'});card.append(caption);
   try{const iq=new URLSearchParams(q);iq.set('attachment_seq',seq);iq.set('image_index',i);const result=await api('/api/history?'+iq);if(!alive(t))return;
    if(result.status!=='ready'||!['image/png','image/jpeg','image/gif','image/webp'].includes(result.mime))throw Error('附件未保留或无法显示');
    caption.replaceWith(el('img',{class:'history-image',loading:'lazy',src:`data:${result.mime};base64,${result.data}`,alt:'会话原始附件 · 事件 '+seq}));
   }catch(e){if(alive(t))caption.textContent='图片不可获得：'+e.message;}
  }
 }
 function card(event,q,t,message){
  const data=event.data||{},msg=message||data.message||(data.content?data:null),time=event.timestamp??event.time;
  const box=el('article',{class:'card history-card'},el('h3',{text:`#${event.seq} · ${types[event.type]||'运行事件 · '+event.type}`}),el('p',{class:'history-meta',text:`${roles[msg?.role]||'运行系统'} · ${time!=null&&time!==''?displayTime(time):'时间未记录'}${data.status?' · '+(states[data.status]||data.status):''}${(data.source||msg?.source)?.kind?' · '+(kinds[(data.source||msg.source).kind]||(data.source||msg.source).kind):''}`}),msg?messageBody(msg):eventBody(event));
  if(event.type==='tool/result')box.prepend(el('h4',{text:'工具 · '+(latest.tool_names?.[data.callId||data.message?.toolCallId]||'名称未记录')}));
  if(event.type==='tool/call')box.prepend(el('h4',{text:'工具 · '+(data.name||data.toolName||'未记录名称')}));
  const links=(latest.tool_links||[]).find(x=>x.seq===event.seq);
  if(links&&(links.deliveries.length||links.jobs.length||links.commits.length))box.append(el('h4',{text:'业务回执（查询时状态）'}),readable(links));
  if(event.estimated_tokens!=null)box.append(el('p',{text:'当前边界消息贡献 · 本地tokenMeter估算 '+event.estimated_tokens+' token（非独立账单）'}));
  box.append(detail(event));void images(box,msg||data,event.seq,q,t);return box;
 }
 async function load(){
  requests.set({...base,session:sessions.value});
  if(!auxiliary.open){status.textContent='逐次请求证据已自动加载；当前上下文与原生历史可在辅助区遍历。';root.setAttribute('aria-busy','false');return;}
  const t=++generation;latest=null;buttons.length=0;context.replaceChildren();events.replaceChildren();busy(true);status.textContent='正在加载上下文与事件…';
  try{
   const q=new URLSearchParams({...base,session:sessions.value,offset:String(offset),context_offset:String(contextOffset),limit:String(pageSize)});if(boundary!==undefined)q.set('boundary',boundary);
   const data=await api('/api/history?'+q);if(!alive(t))return;latest=data;boundary=data.boundary;q.set('boundary',boundary);
   if(data.status!=='ready'){status.textContent='此会话尚无持久日志，或日志已清理。浏览不会创建会话。';return;}
   const c=data.context||{};status.textContent=`epoch ${data.session.epoch} · ${data.session.role==='main'?'主会话':'提取 / 候选会话'} · 父会话 ${data.parent||data.session.parent||'无'} · 已固定 ${boundary} 条事件。可分别翻页遍历两个分区。`;
   context.append(el('h2',{text:'A · 有效上下文'}),el('p',{text:c.notice||'此历史有效上下文不可重建'}));
   const consistency={live_matches_committed:'已核对：当前活跃会话与本页持久边界一致。',live_differs_from_boundary:'当前活跃会话已变化或尚有未提交信息。本页仅显示固定持久边界，不代表此刻完整模型输入。',no_live_session:'当前未打开此会话；仅从原生日志还原，不恢复模型或任务。'};
   context.append(el('p',{text:consistency[c.consistency]||'没有可核对的活跃会话。'}));
   if(c.header){context.append(el('p',{text:`历史请求配置：模型 ${c.header.config?.model||'未记录'} · 输出预算 ${c.header.config?.maxTokens??'未记录'}`}),el('details',{},el('summary',{text:`有效工具定义（${c.header.tools?.length||0} 项）`}),...(c.header.tools||[]).map(tool=>el('section',{},el('h4',{text:tool.name}),readable(tool))),detail(c.header)));}else context.append(el('p',{text:'该边界尚无历史请求配置，不使用现今人格、提示或工具定义补全。'}));
   if(c.status==='ready'){context.append(pagination('context',c));for(const item of c.items){const event={seq:item.seq,type:item.type||item.message.role+'/message',timestamp:item.timestamp,estimated_tokens:item.estimated_tokens,data:{message:item.message}};context.append(card(event,q,t,item.message));}if(!c.total)context.append(el('p',{text:'此边界无有效消息。'}));}
   events.append(el('h2',{text:'B · 全部持久事件'}),el('p',{text:data.coverage}),pagination('events',data));
   for(const event of data.events||[])events.append(card(event,q,t));
   if(!data.events?.length)events.append(el('p',{text:'本页无事件。'}));
   events.append(el('details',{},el('summary',{text:'业务账本：发送 / 记忆提交 / 装载退场（查询时状态）'}),readable({deliveries:data.deliveries,commits:data.commits,loads:data.loads})));
  }catch(e){if(alive(t))status.textContent='自动加载失败：'+e.message+'。可切换选择或重试。';}
  finally{if(alive(t))root.setAttribute('aria-busy','false');}
 }
 async function catalog(){
  requests.clear();
  const t=++generation;boundary=undefined;offset=0;contextOffset=0;latest=null;sessions.replaceChildren();context.replaceChildren();events.replaceChildren();status.textContent='正在列出会话…';busy(true);
  try{base=selection.values();const data=await api('/api/history?'+new URLSearchParams(base));if(!alive(t))return;
   const rows=[...data.sessions].sort((a,b)=>(b.session_id===data.current)-(a.session_id===data.current)||b.epoch-a.epoch);
   sessions.replaceChildren(...rows.map(s=>el('option',{value:s.session_id,text:`${s.session_id===data.current?'当前 · ':''}epoch ${s.epoch} · ${s.role==='main'?'主会话':s.role==='extraction'?'提取子会话':'轮换候选'} · ${s.session_id}`})));
   sessions.disabled=!rows.length;if(!rows.length){status.textContent='此作用域暂无会话。';return;}sessions.value=data.current||rows[0].session_id;await load();
  }catch(e){if(alive(t))status.textContent='暂无可显示的会话：'+e.message;}
  finally{if(alive(t))root.setAttribute('aria-busy','false');}
 }
 selection.onChange(()=>void catalog());sessions.onchange=()=>{boundary=undefined;offset=contextOffset=0;void load();};
 root.append(el('p',{text:'只读原生历史：进入即加载当前会话；切换或翻页自动读取，不创建 agent、不恢复旧任务、不请求模型、不修改会话。A 与 B 共享同一已提交边界；未提交内容不在其中。'}),selection.node,el('label',{},'历史 session',sessions),el('button',{text:'刷新会话与历史边界 / 重试',onclick:()=>void catalog()}),status,el('button',{text:'预览并确认新 epoch 首部',onclick:safe(async()=>{selection.requireWrite();const data=await selection.read('/api/context-head?'+new URLSearchParams(base));const box=el('section',{},el('h3',{text:'新 epoch 首部预览'}),el('p',{text:data.notice}),el('pre',{text:data.rendered}),el('button',{text:'确认暂停后的上下文重置',onclick:safe(async()=>{if(!confirm(data.notice))return;await api('/api/control','POST',{action:'clear_context',...base,expected_generation:data.generation,head_preview:data.preview});await catalog();box.remove()})}));status.after(box)})}),requests.node,el('button',{text:'导出本页原生历史 JSON',onclick:safe(()=>{if(!latest)throw Error('当前没有已加载的历史');const url=URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}));el('a',{href:url,download:'session-history-page.json'}).click();setTimeout(()=>URL.revokeObjectURL(url),1000);})}),el('nav',{class:'history-jump','aria-label':'历史双分区导航'},el('button',{text:'A · 有效上下文',onclick:()=>{auxiliary.open=true;context.scrollIntoView({block:'start'})}}),el('button',{text:'B · 全部事件',onclick:()=>{auxiliary.open=true;events.scrollIntoView({block:'start'})}})),auxiliary);
 await catalog();
}
