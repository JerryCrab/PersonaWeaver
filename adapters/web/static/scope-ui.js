import {el,api,safe,notify} from './api.js';
export async function scopeSelector(prefix,{botOnly=false,preferActive=false}={}){
 let data=await api('/api/overview'),callback=()=>{};
 const bot=el('select',{'aria-label':prefix+'机器人'}),scope=el('select',{'aria-label':prefix+'作用域'}),hint=el('p');
 const current=()=>data.scopes.find(r=>r.scope===scope.value);
 const values=()=>{const row=current();if(!bot.value||!botOnly&&!row)throw Error('请先在总览配置机器人及作用域');return botOnly?{bot_id:bot.value}:{bot_id:row.bot_id,scope_type:row.scope_type,scope_id:row.scope_id}};
 const writable=()=>!!bot.value&&bot.value===data.bot_id&&(botOnly||!!current()&&!current().readonly);
 const scopes=(selected)=>{scope.replaceChildren(...data.scopes.filter(r=>r.bot_id===bot.value).map(r=>el('option',{value:r.scope,text:`${r.scope_type==='group'?'群 group':'私聊 private'} · ${r.scope_id}${r.readonly?' · 历史只读':r.enabled?' · 已启用':' · 已禁用'}`})));if(selected&&[...scope.options].some(o=>o.value===selected))scope.value=selected;else if(preferActive){const first=data.scopes.find(r=>r.bot_id===bot.value&&!r.readonly);if(first)scope.value=first.scope;}scope.disabled=!scope.options.length;hint.textContent=!bot.value?'暂无机器人，请先到总览配置':!botOnly&&!current()?'此机器人暂无作用域，请到总览配置':!writable()?'历史身份 / 已移除作用域：仅可查看，不能提交修改或任务。':'选择来自总览配置；切换选择会清除上一域的显示。';};
 const draw=(oldBot,oldScope)=>{bot.replaceChildren(...data.bots.map(id=>el('option',{value:id,text:id+(id===data.bot_id?' · 当前机器人':' · 历史只读')})));bot.value=data.bots.includes(oldBot)?oldBot:data.bot_id||data.bots[0]||'';bot.disabled=!bot.options.length;scopes(oldScope);};
 draw();bot.onchange=()=>{scopes();callback()};scope.onchange=()=>{scopes(scope.value);callback()};
 const node=el('section',{class:'scope-selector'},el('label',{},prefix+'机器人',bot),...(botOnly?[]:[el('label',{},prefix+'作用域',scope)]),el('button',{type:'button',text:'刷新可选范围',onclick:safe(async()=>{const b=bot.value,s=scope.value;data=await api('/api/overview');draw(b,s);callback();notify('已刷新；失效选择已清除')})}),hint);
 return {node,values,writable,current,bot,scope,read:async url=>{const before=JSON.stringify(values());const result=await api(url);if(before!==JSON.stringify(values()))throw Error('选择已变化，请重新读取');return result},onChange:fn=>{callback=fn},requireWrite:()=>{if(!writable())throw Error('历史选项只读，请在总览选择当前机器人及有效作用域')}};
}
export function connectionSummary(data){
 const state=data.connection_application?.status;
 return el('section',{'aria-label':'连接状态摘要'},el('h2',{text:'连接状态'}),el('p',{text:`NapCat：${data.napcat?.online?'已连接 OneBot WebSocket':'未连接'}。OlivOS：${data.bridge?.bots?.length?'已连接机器人 '+data.bridge.bots.join('、'):'尚无机器人连接'}。`}),el('p',{text:`模型运行进程：${data.dsh?.running?'运行中':'未启动（按需启动）'}。连接配置：${state==='applied'?'已应用':state==='failed'?'应用失败，请核查端口及环境变量':'尚未应用或待核查'}。平台在线不代表模型可用或已获准发送。`}));
}
export async function overviewEditor(){
 const data=await api('/api/overview'),bot=el('input',{'aria-label':'当前机器人 ID',value:data.bot_id}),masters=el('textarea',{'aria-label':'管理员名单',rows:3,value:data.master_accounts.join('\n')}),list=el('div'),rows=[];
 function add(value={scope_type:'group',scope_id:'',adapter:'olivos',enabled:false,silent:true}){
  const type=el('select',{'aria-label':'范围类型'},['group','private'].map(v=>el('option',{value:v,text:v==='group'?'群 group':'私聊 private'})));type.value=value.scope_type;
  const id=el('input',{'aria-label':'作用域 ID',value:value.scope_id}),adapter=el('select',{'aria-label':'接入责任方'},[...new Set(['napcat','olivos',value.adapter])].map(v=>el('option',{value:v,text:v})));adapter.value=value.adapter;
  const enabled=el('input',{type:'checkbox','aria-label':'启用此域',checked:!!value.enabled}),silent=el('input',{type:'checkbox','aria-label':'静默禁止发送',checked:!!value.silent});
  const identityChanged=()=>{if(id.value!==value.scope_id||type.value!==value.scope_type){enabled.checked=false;silent.checked=true}};id.oninput=identityChanged;type.onchange=identityChanged;
  const item={type,id,adapter,enabled,silent},node=el('fieldset',{class:'scope-row'},el('legend',{text:'作用域'}),el('label',{},'群 / 私聊',type),el('label',{},'ID',id),el('label',{},'唯一接入方',adapter),el('label',{},enabled,'启用此域'),el('label',{},silent,'静默禁止发送'),el('button',{type:'button',text:'移除此域',onclick:()=>{rows.splice(rows.indexOf(item),1);node.remove()}}));rows.push(item);list.append(node);
 }
 data.scopes.filter(r=>r.bot_id===data.bot_id&&!r.archived).forEach(add);
 bot.onchange=()=>{if(bot.value!==data.bot_id){list.replaceChildren();rows.length=0;data.scopes.filter(r=>r.bot_id===bot.value).forEach(r=>add({...r,enabled:false,silent:true}));}};
 return el('section',{},el('h2',{text:'当前机器人、作用域与权限'}),el('p',{text:'单 bot 控制：先暂停接纳并等待空闲，再统一保存。更改 bot ID 不迁移记忆或改写历史；旧域转历史只读，新身份使用独立人格/记忆，平台连接关闭，新域必须禁用且静默。修改作用域 ID/类型视为新域，自动取消启用并设为静默。移除作用域保留历史并取消排队任务；重新加入会开启新 epoch。'}),el('form',{class:'overview-form',onsubmit:safe(async e=>{e.preventDefault();const changed=bot.value!==data.bot_id||data.scopes.some(r=>!r.archived&&r.bot_id!==bot.value);if(changed&&!window.confirm('确认更换机器人身份？旧作用域转为只读，旧记忆不会转移，平台连接关闭。新域必须禁用且静默。'))return;await api('/api/overview','PUT',{bot_id:bot.value,master_accounts:masters.value.split('\n').map(x=>x.trim()).filter(Boolean),revision:data.revision,confirm_bot_change:changed,scopes:rows.map(r=>({scope_type:r.type.value,scope_id:r.id.value,adapter:r.adapter.value,enabled:r.enabled.checked,silent:r.silent.checked}))});notify('总览设置已统一保存，仍保持暂停');window.dispatchEvent(new HashChangeEvent('hashchange'))})},el('label',{},'当前机器人 ID',bot),el('label',{},'管理员名单（授权账号标识，每行一项）',masters),el('p',{text:'名单决定已有后台账号的访问权限；新登录账号仍用 CLI admin 创建。统一保存必须保留当前登录管理员，避免锁死后台。'}),list,el('button',{type:'button',text:'添加作用域',onclick:()=>add()}),el('button',{type:'submit',text:'统一保存机器人、作用域和管理员'})));
}
