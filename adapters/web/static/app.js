import {displayJSON} from './time-display.js';
import {assets} from './assets-ui.js';
import {scopeSelector,overviewEditor,connectionSummary} from './scope-ui.js';
import {parseConfig,configFields,prompts as promptPage,history as historyPage} from './p5.js';
import {el,api,safe,notify,setCsrf} from './api.js';
const root=document.querySelector('#main');let actor;
function heading(text){const page=el('div');root.replaceChildren(el('h1',{text}),page);document.querySelector('#location').textContent=text;return page}
function json(value){return el('pre',{text:displayJSON(value)})}
function input(label,value=''){const field=el('input',{value});return {field,node:el('label',{},label,field)}}
function select(label,values){const field=el('select',{},values.map(value=>el('option',{value,text:value})));return {field,node:el('label',{},label,field)}}
function login(){const root=heading('登录管理台');const user=input('账号'),password=input('密码');password.field.type='password';const form=el('form',{onsubmit:safe(async event=>{event.preventDefault();const result=await api('/api/auth/login','POST',{username:user.field.value,password:password.field.value});actor=result.actor;setCsrf(result.csrf);document.querySelector('#actor').textContent=actor.username;document.querySelector('#logout').hidden=false;await route()})},user.node,password.node,el('button',{text:'登录',type:'submit'}));root.append(form)}
async function overview(){const root=heading('总览与控制');const data=await api('/api/status');root.append(el('p',{text:data.enabled?'本体正在接纳消息':'本体已暂停接纳消息'}),el('div',{class:'toolbar'},['start','pause','reconnect'].map((action,i)=>el('button',{text:['启动接纳','暂停接纳','重连平台'][i],onclick:safe(async()=>{await api('/api/control','POST',{action});await overview()})}))));
 if(data.epoch_blocks?.length)root.append(el('p',{role:'alert',text:'工具合同已升级，需要人工新会话。请全局暂停并等待空闲，在记忆页重置受影响域的当前上下文。重置取消排队输入、未完成提取与退场任务；旧上下文保留离线但不再接续，记忆库保留。'}));
 root.append(el('p',{text:'容量触顶时输入有界排队；总结可能丢失语义或原图细节，不能替代原始历史。轮换失败不丢弃旧会话，可核查后重试。budget_no_snapshot_manual_reset 表示没有合法完整快照，已停止自动续接；请暂停并等待空闲后人工重置上下文。重置取消排队输入及未完成义务，保留旧日志、交付回执与记忆库。'}));
 for(const task of data.rotations||[])if(task.status==='failed')root.append(el('button',{text:'重试轮换 '+task.job_id,onclick:safe(async()=>{await api('/api/control','POST',{action:'retry_rotation',job_id:task.job_id});await overview()})}));
 const media=el('section',{'aria-label':'图片缓存与退场'},el('h2',{text:'图片缓存与退场'}),el('p',{text:`受管缓存 ${data.media?.cache_bytes||0} bytes。普通描述不外发；退场恢复不会重新描述或重发群消息。恢复操作需先暂停并等待空闲。`}));
 for(const session of data.media?.sessions||[])if(session.pending_read_seq!=null&&!session.released){
  const scope=data.scopes.find(row=>row.session_id===session.session_id);
  if(scope)media.append(el('button',{text:'恢复回读图片退场 '+session.pending_read_seq,onclick:safe(async()=>{await api('/api/control','POST',{action:'recover_media',scope:scope.scope,input_seq:session.pending_read_seq});await overview()})}));
 }
 for(const session of data.media?.sessions||[])for(const batch of session.batches||[]){
  const scope=data.scopes.find(row=>row.session_id===session.session_id);
  media.append(el('p',{text:`输入 ${batch.input_seq} · ${batch.status}${batch.error?' · '+batch.error:''} · ${batch.image_ids.length} 张`}),...(!session.released&&scope&&batch.status==='description_committed'?[el('button',{text:'重试图片退场 '+batch.input_seq,onclick:safe(async()=>{await api('/api/control','POST',{action:'recover_media',scope:scope.scope,input_seq:batch.input_seq});await overview()})})]:[]));
 }
 if(data.media?.cleanup?.some(item=>item.status==='pending'))media.append(el('button',{text:'重试退役图片回收',onclick:safe(async()=>{await api('/api/control','POST',{action:'retry_media_cleanup'});await overview()})}));
 root.append(media);
 root.append(connectionSummary(data),await overviewEditor(),el('details',{},el('summary',{text:'输入、交付与运行状态（高级详情）'}),json(data)));}
async function config(){const root=heading('连接与配置');const snapshot=await api('/api/config');const editor=el('textarea',{value:JSON.stringify({...snapshot.value,permissions:undefined,enabled:undefined,napcat:{...snapshot.value.napcat,bot_id:undefined}},null,2),rows:30,'aria-label':'产品配置'});root.append(configFields(snapshot,editor),el('p',{text:'凭据仅填写环境变量名。NapCat 连接默认关闭；地址为 OneBot WS 服务。普通保存不会重置会话。修改模型请先全局暂停并等待空闲，再明确切换：所有作用域启用新session/generation，取消排队输入、未完成提取及退场任务；旧上下文保留离线但不再注入，记忆库保留。'}),editor,el('button',{text:'保存配置',onclick:safe(async()=>{const saved=await api('/api/config','PUT',parseConfig(snapshot,editor),{'If-Match':snapshot.revision});notify('配置已保存。'+(saved.application?.connection_error?'平台连接应用失败，请查看总览并核查环境变量/端口。':saved.application?.web_restart_required?'管理服务监听参数将在重启后生效。':'运行参数已受理；模型和平台连通状态请分别验证。'));await config()})}),el('button',{text:'明确重置会话并切换模型',onclick:safe(async()=>{if(!window.confirm('确认重置全部活动上下文并取消排队输入、未完成提取与退场任务？旧历史保留离线，不会接续到新会话。'))return;await api('/api/control','POST',{action:'switch_configuration',operation_id:crypto.randomUUID(),revision:snapshot.revision,value:parseConfig(snapshot,editor),confirm_reset:true});notify('配置已切换，仍暂停；新会话将在下次处理时加载新配置');await config()})}),el('button',{text:'继续未完成配置切换',onclick:safe(async()=>{await api('/api/control','POST',{action:'resume_config_switch'});notify('配置切换已完成，仍暂停');await config()})}));}
async function memory(){const root=heading('记忆浏览');const selection=await scopeSelector('记忆'),kind=select('记忆类型',['event','profile','knowledge']);const output=el('section');selection.onChange(()=>output.replaceChildren());root.append(el('p',{text:'记忆保留内容和版本，不提供逐条来源树。当前不提供人工记忆编辑、删除或清空，也不承诺个人数据的全介质擦除。模型提取的撤销记录保留版本历史。'}),el('form',{onsubmit:safe(async event=>{event.preventDefault();const query=new URLSearchParams({...selection.values(),kind:kind.field.value});const result=await selection.read('/api/memory?'+query);output.replaceChildren(el('p',{text:result.items.length?`共 ${result.items.length} 条记录（每页最多 50 条）`:'此作用域暂无该类记忆'}),...result.items.map(item=>el('article',{class:'card'},el('h2',{text:item.display_name||item.person_id||item.event_id||item.entry_id}),el('p',{text:item.summary||item.text||item.legacy_description||'人物画像'}),el('small',{text:`版本 ${item.revision??'历史段落'} · ${item.memory_status||item.status||'保留'}`}),el('button',{text:'查看内容',type:'button',onclick:safe(async()=>{const detail=new URLSearchParams(query);detail.set('id',item.person_id||item.event_id||item.entry_id);const value=await selection.read('/api/memory?'+detail);let box=output.querySelector('.detail');if(!box){box=el('section',{class:'detail'});output.append(box)}box.replaceChildren(el('h2',{text:'记忆内容'}),...(value.entries||[]).map(entry=>el('p',{text:`${entry.category} · ${entry.status}：${entry.text}`})),value.legacy_description?el('p',{text:value.legacy_description}):null,value.summary?el('p',{text:value.summary}):null,json(value),...(['event'].includes(kind.field.value)?[el('button',{text:'查看事件历史版本',onclick:safe(async()=>{detail.set('history','1');box.append(json(await selection.read('/api/memory?'+detail)))})})]:[]))})}))))})},selection.node,kind.node,el('button',{type:'submit',text:'浏览记忆'})),output);await maintenance(root);}
async function maintenance(root){
 const selection=await scopeSelector('维护'),generation=el('input',{'aria-label':'当前 generation（自动读取）',readOnly:true,value:selection.current()?.generation??''});selection.onChange(()=>generation.value=selection.current()?.generation??'');
 const values=()=>selection.values();
 root.append(el('section',{},el('h2',{text:'导出与人工维护'}),el('p',{text:'工具合同升级需要人工新会话：请先全局暂停并等待空闲，再重置当前上下文。重置取消本域排队输入、未完成提取和退场任务，旧上下文仅离线保留、不再接续；记忆库保留。本版本不提供人工记忆编辑或删除；上下文重置不删除记忆或离线历史。'}),selection.node,el('label',{},'当前 generation（自动读取）',generation),
 el('button',{text:'导出本域全部记忆 JSON',onclick:safe(async()=>{const data=await selection.read('/api/memory?'+new URLSearchParams({...values(),export:'1'}));const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=el('a',{href:url,download:'memories.json'});a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)})}),
 ...['clear_context'].map((action,i)=>el('button',{text:'重置当前上下文',onclick:safe(async()=>{selection.requireWrite();if(!window.confirm('确认执行？将取消本域排队输入、未完成提取和退场任务，旧上下文不再接续。记忆与离线历史保留；此操作不是删除记忆。'))return;const result=await api('/api/control','POST',{action,...values(),expected_generation:selection.current().generation});notify(JSON.stringify(result));selection.current().generation=result.generation;generation.value=result.generation})}))));
}
async function test(){const root=heading('隔离测试');const text=input('合成测试消息','hello'),silent=el('input',{type:'checkbox'}),output=el('section');root.append(el('p',{text:'使用临时数据库和模拟发送器；不会发向真实群，也不会调用模型。'}),text.node,el('label',{},silent,'验证静默禁止发送'),el('button',{text:'运行隔离测试',onclick:safe(async()=>output.replaceChildren(json(await api('/api/test','POST',{text:text.field.value,silent:silent.checked}))))}),output);}
async function diagnostics(){
 const root=heading('模型运行诊断');const selection=await scopeSelector('诊断'),output=el('section');let latest;selection.onChange(()=>{latest=null;output.replaceChildren()});
 root.append(el('p',{text:'显示实际协调器执行及dsh模型/工具事件。一次执行可能含多个模型步骤，不是HTTP调用次数。无请求/输出正文、凭据。未报告token、缓存、费用和HTTP状态显示为不可获得，不按0计算。仅导出当前页最多100次执行。'}),selection.node,
 el('button',{text:'查看运行诊断',onclick:safe(async()=>{latest=await selection.read('/api/diagnostics?'+new URLSearchParams(selection.values()));output.replaceChildren(json(latest))})}),
 el('button',{text:'导出当前页诊断 JSON',onclick:safe(async()=>{if(!latest)throw Error('请先查看诊断');const url=URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}));el('a',{href:url,download:'diagnostics.json'}).click();setTimeout(()=>URL.revokeObjectURL(url),1000)})}),output);
}
async function context(){
 const root=heading('实际模型上下文');const selection=await scopeSelector('上下文'),output=el('section');selection.onChange(()=>output.replaceChildren());
 root.append(el('p',{text:'仅授权管理员可查看。内容含人类消息、召回记忆及内部assistant文本；内部文本不代表已发群。退场历史保留离线审计。水位由tokenMeter估计或实际usage校准，缓存未报告时不可获得，不保证命中。定时召回不唤醒模型。'}),el('form',{class:'context-form',onsubmit:safe(async event=>{event.preventDefault();const value=await selection.read('/api/context?'+new URLSearchParams(selection.values()));output.replaceChildren(value.status==='ready'?el('p',{text:`当前 epoch ${value.epoch} · 图片 ${value.media.count} 张 / ${value.media.bytes} 字节 · 上下文含输出预留 ${(value.waterline*100).toFixed(1)}% · 唤醒 ${value.recall?.wake_count??0} / 词法召回 ${value.recall?.recall_count??0}`}):el('p',{text:value.status==='busy'?'当前轮次处理中，请稍后刷新':'会话尚未开始'}),json(value))})},selection.node,el('button',{type:'submit',text:'查看实际上下文'})),output);
}
async function jobs(){
 const root=heading('记忆提取任务');const selection=await scopeSelector('任务'),kind=select('任务类型',['all','person','knowledge']),instruction=input('更新意图','提取值得长期保留的记忆'),person=input('目标人物 ID（person 必填）'),output=el('section');
 selection.onChange(()=>output.replaceChildren());
 const values=()=>selection.values();
 const refresh=async()=>{const result=await selection.read('/api/jobs?'+new URLSearchParams(values()));output.replaceChildren(...result.jobs.map(job=>el('article',{class:'card'},el('h2',{text:job.operation_id}),el('p',{text:`状态 ${job.status} · 阶段 ${job.phase||'待快照'} · 尝试 ${job.attempt}`}),json(job),...(job.error==='tool_contract_changed_manual_epoch_required'?[el('p',{role:'alert',text:'需要人工新会话：先全局暂停并等待空闲，再到记忆页重置本域当前上下文。将取消排队输入和未完成任务；旧上下文不再接续，记忆库保留。'})]:[]),...((job.error!=='tool_contract_changed_manual_epoch_required'&&['failed','interrupted'].includes(job.status))?[el('button',{text:'重试此任务',onclick:safe(async()=>{selection.requireWrite();await api('/api/jobs','POST',{action:'retry',job_id:job.operation_id});await refresh()})})]:[]))))};
 root.append(el('p',{text:'受理返回 job ID，不代表更新完成。all 在同一分支依次执行事件、人物、知识；目标更新只执行指定阶段。需要已有完整会话；暂停时任务排队，启动后执行。失败可能已有部分提交，重试保留同一快照和提交记录。任务不会重置主会话，内部文本不是人类陈述。'}),el('form',{class:'context-form',onsubmit:safe(async e=>{e.preventDefault();await refresh()})},selection.node,el('button',{type:'submit',text:'查看任务'})),el('div',{class:'context-form'},kind.node,instruction.node,person.node,el('button',{text:'受理后台提取',onclick:safe(async()=>{selection.requireWrite();const result=await api('/api/jobs','POST',{...values(),kind:kind.field.value,instruction:instruction.field.value,...(kind.field.value==='person'?{target_person_id:person.field.value}:{}),operation_id:crypto.randomUUID()});notify(`任务已受理：${result.job_id}，尚未完成`);await refresh()})})),output);
}
async function persona(){
 const root=heading('机器人核心人格');const selection=await scopeSelector('人格',{botOnly:true}),panel=el('section');let snapshot;
 selection.onChange(()=>{snapshot=null;panel.replaceChildren()});
 const required=['姓名','身份','性格','说话风格','兴趣话题','安全守则'];
 function draw(){
  const value=structuredClone(snapshot.value),ids=Object.fromEntries(snapshot.structure.sections.map(s=>[s.name,s.entries.map(e=>e.id)])),fields=el('div');
  const render=()=>{fields.replaceChildren();for(const key of [...required,...Object.keys(value).filter(k=>!required.includes(k))]){
   const section=el('section',{class:'card'},el('h2',{text:key}));
   if(snapshot.guidance[key])section.append(el('p',{text:snapshot.guidance[key]}));
   if(Array.isArray(value[key])){
    value[key].forEach((text,i)=>{const edit=input(key+' 第'+(i+1)+'条',text);edit.field.oninput=()=>value[key][i]=edit.field.value;
     section.append(el('div',{},edit.node,el('button',{text:'上移',type:'button',onclick:()=>{if(i){[value[key][i-1],value[key][i]]=[value[key][i],value[key][i-1]];[ids[key][i-1],ids[key][i]]=[ids[key][i],ids[key][i-1]];render()}}}),el('button',{text:'下移',type:'button',onclick:()=>{if(i+1<value[key].length){[value[key][i+1],value[key][i]]=[value[key][i],value[key][i+1]];[ids[key][i+1],ids[key][i]]=[ids[key][i],ids[key][i+1]];render()}}}),el('button',{text:'删除条目',type:'button',onclick:()=>{value[key].splice(i,1);ids[key].splice(i,1);render()}}))) });
    if(!value[key].length)section.append(el('p',{text:'列表为空，固定说明仍保留。'}));
    section.append(el('button',{text:'添加条目',type:'button',onclick:()=>{value[key].push('');ids[key].push(null);render()}}));
   }else{const edit=el('textarea',{'aria-label':key,rows:key==='姓名'?1:4,value:value[key]});edit.oninput=()=>value[key]=edit.value;section.append(edit)}
   if(!required.includes(key))section.append(el('button',{text:'删除自定义字段',type:'button',onclick:()=>{delete value[key];delete ids[key];render()}}));fields.append(section);
  }};render();
  const extra=input('自定义字段名'),kind=select('自定义字段类型',['文本','列表']);
  panel.replaceChildren(el('p',{text:`机器人 ${snapshot.bot_id} · 已保存版本 ${snapshot.revision}。保存只影响新epoch；旧会话和在途任务不变。`}),json(snapshot.epochs),fields,extra.node,kind.node,
   el('button',{text:'添加自定义字段',onclick:safe(async()=>{const key=extra.field.value.trim();if(!key||Object.hasOwn(value,key))throw Error('字段为空或重名');value[key]=kind.field.value==='列表'?[]:'';ids[key]=kind.field.value==='列表'?[]:[null];render()})}),
   el('button',{text:'保存人格新版本',onclick:safe(async()=>{selection.requireWrite();snapshot=await api('/api/persona','PUT',{bot_id:snapshot.bot_id,revision:snapshot.revision,value,ids});notify('人格已保存，仅新epoch采用');draw()})}));
  panel.append(el('button',{text:'查看全部人格版本、差异与演化记录',onclick:safe(async()=>{
   const history=await api('/api/persona/history?'+new URLSearchParams({bot_id:snapshot.bot_id}));
   const records=el('section',{class:'card'},el('h2',{text:`人格历史（${history.versions.length} 个完整版本，${history.proposals.length} 次演化）`}),json(history.epochs));
   records.append(el('p',{text:'演化材料仅包含压缩任务 cursor 之前的有效上下文；已退场原文/原图不会复活，边界后新消息不包含。明显账号检查不能识别所有隐晦成员描述，请检查提案与版本。'}));
   for(const version of history.versions)records.append(el('details',{},el('summary',{text:`版本 ${version.revision} · ${version.source}`}),json(version),el('button',{text:'预览回退到此版',onclick:safe(async()=>{
    const body={bot_id:snapshot.bot_id,target_revision:version.revision,revision:snapshot.revision};
    const preview=await api('/api/persona/rollback','POST',{...body,preview:true});
    const confirmation=el('section',{},json(preview),el('button',{text:'确认回退并创建新版本',onclick:safe(async()=>{selection.requireWrite();snapshot=await api('/api/persona/rollback','POST',body);notify('回退已创建递增新版本，旧epoch不变');draw()})}));records.append(confirmation);
   })})));
   records.append(el('h3',{text:'演化阶段（含未应用提案）'}),json(history.proposals));panel.append(records);
  })}));
  for(const old of snapshot.imports||[])panel.append(el('section',{class:'card'},el('h2',{text:'旧人格原文 · 显式导入'}),el('p',{text:old.original_text}),el('button',{text:'确认保留原文并导入此机器人',onclick:safe(async()=>{selection.requireWrite();snapshot=await api('/api/persona','POST',{bot_id:snapshot.bot_id,revision:snapshot.revision,operation_id:old.operation_id});notify('原文已作为自定义字段保存，新epoch采用');draw()})})));
 }
 root.append(el('p',{text:'同一机器人在各作用域共享保存的人格，不同机器人隔离。必填字段不能删除；兴趣话题与安全守则的引导说明固定。'}),el('form',{onsubmit:safe(async e=>{e.preventDefault();snapshot=await selection.read('/api/persona?'+new URLSearchParams(selection.values()));draw()})},selection.node,el('button',{type:'submit',text:'查看人格'})),panel);
}
async function route(){if(!actor)return login();await ({assets:()=>assets(heading),overview,config,memory,test,diagnostics,context,jobs,persona,prompts:()=>promptPage(root,heading),history:()=>historyPage(root,heading)}[location.hash.slice(1)]||overview)()}
document.querySelector('#logout').onclick=safe(async()=>{await api('/api/auth/logout','POST',{});actor=null;setCsrf('');document.querySelector('#logout').hidden=true;login()});
window.addEventListener('hashchange',safe(route));login();
