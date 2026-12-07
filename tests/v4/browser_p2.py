from DeepSeekRP.tests.v4.browser_scope import select_scope
"""Actual P2 UI regression. Browser plugin not available; existing Playwright."""
import json
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
from DeepSeekRP.tests.v4.test_runtime import Provider, NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository

with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{'PW_TEST_KEY':'synthetic'}):
 provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];provider.only_internal=True
 worker=threading.Thread(target=provider.serve_forever,daemon=True);worker.start()
 app=Application(root,NODE)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master']
  cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic')
  app.config.update(cfg['value'],cfg['revision'])
  salt='03'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  scope=app.control.configure_scope('bot','group','g','test',True)
  app.memory.apply(('bot','group','g'),'event','event',0,dict(summary='部署向导 browser-old',period_start='2026-01-01',period_end='2026-01-02'),'initial')
  message=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m',text='部署向导',segments=[])
  app.control.accept(message,'test');app._drain(scope['scope']);app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');assert page.title()=='PersonaWeaver · 管理台'
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('button',name='启动接纳',exact=True).click()
   expect(page.get_by_text('本体正在接纳消息',exact=True)).to_be_visible()
   def wait_outbox():
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
     with app.db.transaction(read_only=True) as c:
      if c.execute('SELECT cursor FROM recall_epochs WHERE session_id=?',(scope['session_id'],)).fetchone()[0]==c.execute('SELECT max(seq) FROM memory_changes').fetchone()[0]:return
     time.sleep(.05)
    raise AssertionError('scheduler did not consume outbox')
   def context():
    page.get_by_role('link',name='实际模型上下文',exact=True).click()
    select_scope(page,'上下文','bot','group','g')
    with page.expect_response(lambda r:'/api/context?' in r.url) as received:page.get_by_role('button',name='查看实际上下文').click()
    response=received.value.json()
    expect(page.locator('pre')).to_have_text(json.dumps(response,ensure_ascii=False,indent=2))
    expect(page.locator('pre')).to_contain_text('"status": "ready"')
    return json.loads(page.locator('pre').inner_text())
   first=context();assert 'browser-old' in json.dumps(first['messages']);assert first['requests'][0]['usage']['inputTokens']==10
   def memory():
    page.get_by_role('link',name='记忆',exact=False).click();select_scope(page,'记忆','bot','group','g')
    page.get_by_role('button',name='浏览记忆',exact=True).click();page.get_by_role('button',name='查看内容',exact=True).click()
   memory();expect(page.get_by_label('编辑记忆 JSON')).to_have_count(0)
   expect(page.get_by_role('button',name='删除当前记忆',exact=True)).to_have_count(0)
   # 合成模型仓储提交夹具；后台只能观察同一outbox，不能直接编辑。
   app.memory.apply(('bot','group','g'),'event','event',1,dict(summary='部署向导 browser-new',period_start='2026-01-01',period_end='2026-01-02'),'model-update')
   wait_outbox();assert len(provider.calls)==1
   updated=context();assert 'browser-new' in json.dumps(updated['messages']) and 'browser-old' not in json.dumps(updated['messages'])
   from DeepSeekRP.tests.v4.memory_fixtures import delete_fixture
   delete_fixture(app.memory,('bot','group','g'),'event','event',2,'model-delete')
   wait_outbox();deleted=context();assert 'browser-new' not in json.dumps(deleted['messages'])
   assert deleted['ledger'][0]['status']=='superseded' and deleted['ledger'][-1]['status']=='deleted'
   page.screenshot(path='/tmp/pw-p2-desktop.png');page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-p2-mobile.png')
   assert not errors,errors
   print('P2 browser PASS: login → actual context/usage → removed edit/delete controls → model fixture outbox update → model fixture deletion → retirement; no model wake; desktop/mobile; pageerror 0')
   browser.close()
 finally:app.close();provider.shutdown();provider.server_close();worker.join()
