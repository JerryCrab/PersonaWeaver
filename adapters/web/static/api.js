import {rememberTimes} from './time-display.js';
export const el=(tag,props={},...children)=>{const n=document.createElement(tag);for(const [k,v] of Object.entries(props)){if(k.startsWith('on'))n.addEventListener(k.slice(2).toLowerCase(),v);else if(k==='class')n.className=v;else if(k==='text')n.textContent=v;else if(k in n)n[k]=v;else n.setAttribute(k,v)}for(const child of children.flat())if(child!=null)n.append(child instanceof Node?child:document.createTextNode(String(child)));return n};
let csrf='';
export const setCsrf=value=>csrf=value;
let noticeTimer;
export function notify(text,error=false){
 // 每条新提示重新拥有完整显示期，旧提示的定时器不能隐藏它。
 clearTimeout(noticeTimer);noticeTimer=undefined;
 const n=document.querySelector('#notice');if(!n)return;
 n.hidden=false;n.textContent=text;n.className=error?'error':'';
 noticeTimer=setTimeout(()=>{n.hidden=true;noticeTimer=undefined},9000);
}
export async function api(path,method='GET',body,headers={}){const response=await fetch(path,{method,headers:{'Content-Type':'application/json','X-PW-Display-Time':'1','X-CSRF-Token':csrf,...headers},...(body===undefined?{}:{body:JSON.stringify(body)})});const data=await response.json();rememberTimes(data._pw_time_display);delete data._pw_time_display;if(!response.ok){const messages={stage_output_and_prompt_leave_no_input_budget:'阶段输出和提示预留超过日常硬水位，请增加日常目标或降低输出预算',stage_output_exceeds_model_capacity:'阶段输出不能超过模型最大输出能力',base64_leaves_no_request_headroom:'单消息图片base64膨胀后，完整请求至少需要保留1MiB余量',transport_cannot_carry_message_budget:'WS与IPC上限不足以承载单消息图片base64和元数据',single_image_exceeds_message_budget:'单图上限不能大于单消息原图合计上限',idle_exceeds_task_deadline:'流空闲期限不能大于各阶段总期限',overview_revision_conflict:'总览已被其他操作修改，请刷新后重新核对并提交',pause_and_wait_for_idle_required:'请先暂停接纳，并等待当前任务和发送结束',pending_execution_or_delivery:'仍有执行或发送未结束，请稍后重试',keep_current_administrator_required:'请保留当前登录管理员，避免失去后台访问权限',configuration_switch_pending_resume_required:'上次设置尚未完成，请到连接与配置继续未完成配置切换',duplicate_scope:'同一类型的作用域 ID 不能重复',new_bot_scopes_must_be_disabled_and_silent:'更换机器人时，新作用域必须保持禁用且静默'};throw Error(messages[data.error]||data.error||response.status);}return data}
export const safe=fn=>async event=>{try{await fn(event)}catch(error){notify(error.message,true)}};
