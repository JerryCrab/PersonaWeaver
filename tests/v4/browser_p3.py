from DeepSeekRP.tests.v4.browser_scope import select_scope
"""P3 actual admin interaction; Browser plugin not available, existing Playwright."""
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.tests.v4.test_p3_runtime import JobProvider,synthetic_old_contract
from DeepSeekRP.tests.v4.test_runtime import NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository

with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'PW_TEST_KEY':'synthetic'}):
 provider=ThreadingHTTPServer(('127.0.0.1',0),JobProvider)
 for k,v in dict(calls=[],child_started=threading.Event(),release=threading.Event(),block_phase=None,fail_phase='knowledge',request_job=False,propose_forbidden=False).items():setattr(provider,k,v)
 threading.Thread(target=provider.serve_forever,daemon=True).start();app=Application(root,NODE)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master']
  cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');app.config.update(cfg['value'],cfg['revision'])
  salt='05'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  scope=app.control.configure_scope('b','group','g','test',True)
  app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='m',text='本人叫小明',segments=[]),'test');app._drain(scope['scope']);app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');assert page.title()=='PersonaWeaver · 管理台'
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('button',name='启动接纳',exact=True).click();expect(page.get_by_text('本体正在接纳消息',exact=True)).to_be_visible()
   page.get_by_role('link',name='后台提取任务',exact=True).click()
   select_scope(page,'任务','b','group','g')
   page.get_by_role('button',name='受理后台提取',exact=True).click();expect(page.get_by_role('status')).to_contain_text('尚未完成')
   def wait_status(status):
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:
     result=app.jobs.view(scope['scope'])['jobs']
     if result and result[0]['status']==status:
      page.get_by_role('button',name='查看任务',exact=True).click()
      expect(page.locator('article p')).to_contain_text('状态 '+status);return result[0]
     time.sleep(.1)
    raise AssertionError(result)
   failed=wait_status('failed');assert failed['phase']=='knowledge';assert len(failed['commits'])==1
   provider.fail_phase=None
   page.get_by_role('button',name='重试此任务',exact=True).click()
   result=wait_status('complete');assert len(result['commits'])==2 and result['attempt']==2
   assert app.control.scope(scope['scope'])['session_id']==scope['session_id']
   page.evaluate('window.scrollTo(0,0)');page.screenshot(path='/tmp/pw-p3-desktop.png');page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-p3-mobile.png')
   page.set_viewport_size({'width':1440,'height':1000})
   page.goto(f'http://127.0.0.1:{app.web.server_port}/#overview');page.get_by_role('button',name='暂停接纳',exact=True).click()
   expect(page.get_by_text('本体已暂停接纳消息',exact=True)).to_be_visible()
   app.dsh.close();app.opened.clear();synthetic_old_contract(root,scope['session_id'])
   page.get_by_role('link',name='后台提取任务',exact=True).click()
   select_scope(page,'任务','b','group','g')
   page.get_by_role('button',name='受理后台提取',exact=True).click()
   expect(page.get_by_role('status')).to_contain_text('尚未完成')
   deadline=time.monotonic()+10
   while len(app.jobs.view(scope['scope'])['jobs'])<2 and time.monotonic()<deadline:time.sleep(.05)
   oldjob=app.jobs.view(scope['scope'])['jobs'][0]['operation_id'];assert oldjob!=result['operation_id'];calls=len(provider.calls)
   page.goto(f'http://127.0.0.1:{app.web.server_port}/#overview');page.get_by_role('button',name='启动接纳',exact=True).click()
   deadline=time.monotonic()+20
   while app.jobs.get(oldjob)['status']!='failed' and time.monotonic()<deadline:time.sleep(.1)
   assert app.jobs.get(oldjob)['error']=='tool_contract_changed_manual_epoch_required',app.jobs.get(oldjob)
   assert len(provider.calls)==calls
   page.goto(f'http://127.0.0.1:{app.web.server_port}/#jobs')
   select_scope(page,'任务','b','group','g');page.get_by_role('button',name='查看任务',exact=True).click()
   expect(page.get_by_role('alert')).to_contain_text('需要人工新会话')
   expect(page.get_by_role('button',name='重试此任务',exact=True)).to_have_count(0)
   page.goto(f'http://127.0.0.1:{app.web.server_port}/#overview')
   expect(page.get_by_role('alert')).to_contain_text('取消排队输入')
   page.screenshot(path='/tmp/pw-p3-epoch-block.png')
   app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='upgrade-queued',text='synthetic',segments=[]),'test')
   page.get_by_role('button',name='暂停接纳',exact=True).click()
   expect(page.get_by_text('本体已暂停接纳消息',exact=True)).to_be_visible()
   page.goto(f'http://127.0.0.1:{app.web.server_port}/#memory')
   select_scope(page,'维护','b','group','g')
   confirmations=[]
   def confirm(dialog):confirmations.append(dialog.message);dialog.accept()
   page.on('dialog',confirm)
   reset_evidence={'requests':[],'responses':[],'request_failures':[]}
   def reset_request(request):
    return request.method=='POST' and request.url.endswith('/api/control') and request.post_data_json.get('action')=='clear_context'
   page.on('request',lambda r:reset_evidence['requests'].append(r.post_data_json) if reset_request(r) else None)
   page.on('response',lambda r:reset_evidence['responses'].append({'status':r.status}) if reset_request(r.request) else None)
   page.on('requestfailed',lambda r:reset_evidence['request_failures'].append(r.failure) if reset_request(r) else None)
   page.context.tracing.start(screenshots=True,snapshots=True,sources=True)
   try:
    # 等待本次操作的HTTP响应，而非把旧任务提示当作重置操作的完成信号。
    with page.expect_response(lambda r:reset_request(r.request)) as resetting:
     page.get_by_role('button',name='重置当前上下文',exact=True).click()
    response=resetting.value;reset_evidence['response_body']=response.json()
    assert response.status==200,reset_evidence
    body=reset_evidence['response_body'];assert body['status']=='complete',body
    assert body['generation']==scope['generation']+1,body
    assert len(reset_evidence['requests'])==1,reset_evidence
    assert '取消本域排队输入' in confirmations[0] and '旧上下文不再接续' in confirmations[0]
    assert app.jobs.get(oldjob)['status']=='cancelled'
    with app.db.transaction(read_only=True) as c:assert c.execute("SELECT status FROM inputs WHERE message_id='upgrade-queued'").fetchone()[0]=='failed'
    assert app.memory.read(('b','group','g'),'profile','p')['revision']==1
    current=app.control.scope(scope['scope'])
    assert current['session_id']!=scope['session_id'] and current['generation']==body['generation'],current
    expect(page.get_by_label('当前 generation（自动读取）')).to_have_value(str(body['generation']))
    expect(page.locator('#notice')).to_contain_text('"status":"complete"')
    expect(page.locator('#notice')).to_be_visible()
    reset_evidence['passed']=True
   except BaseException:
    page.screenshot(path='/tmp/pw-t13-p3-reset-failure.png',full_page=True)
    raise
   finally:
    # 失败同样保存HTTP/持久结果/DOM和trace；不增加sleep、不吞断言。
    with app.db.transaction(read_only=True) as c:
     reset_evidence['input_status']=c.execute("SELECT status FROM inputs WHERE message_id='upgrade-queued'").fetchone()[0]
    reset_evidence.update(scope=app.control.scope(scope['scope']),job_status=app.jobs.get(oldjob)['status'],
                          profile_revision=app.memory.read(('b','group','g'),'profile','p')['revision'],confirmations=confirmations,
                          notice=page.locator('#notice').evaluate('(n)=>({text:n.textContent,hidden:n.hidden})'),page_errors=errors)
    Path('/tmp/pw-t13-p3-reset-evidence.json').write_text(json.dumps(reset_evidence,ensure_ascii=False,indent=2))
    page.context.tracing.stop(path='/tmp/pw-t13-p3-reset-trace.zip')
    print('P3 reset evidence: '+json.dumps(reset_evidence,ensure_ascii=False))
   page.goto(f'http://127.0.0.1:{app.web.server_port}/#overview');expect(page.get_by_role('alert')).to_have_count(0)
   assert not errors,errors
   print('P3 browser PASS: authenticated manual job → actual scheduler → partial failure/commits → retry same snapshot → complete; cold old epoch blocks before wire → visible manual-reset warning/impact → reset cancels queued input/job and retains memory; desktop/mobile; pageerror 0')
   browser.close()
 finally:app.close();provider.shutdown();provider.server_close()
