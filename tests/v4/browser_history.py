import os
"""单项history交互回归；原生合成历史，浏览过程不得产生Provider或会话写入。"""
import base64
import json
import tempfile
import threading
import time
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.tests.v4.test_runtime import Provider,NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.history import view
from DeepSeekRP.personaweaver.config_switch import reset_scope
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
from DeepSeekRP.tests.v4.browser_scope import select_scope

started=time.monotonic()
with tempfile.TemporaryDirectory() as root,patch.dict('os.environ',{'PW_TEST_KEY':'synthetic'}):
 provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];provider.only_internal=True
 threading.Thread(target=provider.serve_forever,daemon=True).start();app=Application(root,NODE)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master'];cfg['value']['napcat']['bot_id']='bot';cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');app.config.update(cfg['value'],cfg['revision'])
  salt='14'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  row=app.control.configure_scope('bot','group','g','test',True)
  def message(ident,text,segments=[]):
   app.control.accept(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id=ident,text=text,segments=segments),'test');app._drain(row['scope']);assert app.control.status()['inputs'][0]['status']=='complete'
  message('old','历史 epoch 正文');old=row['session_id']
  with app.db.transaction() as c:reset_scope(c,row['scope'],'synthetic-history-test')
  row=app.control.scope(row['scope'])
  provider.only_internal=False # 合成工具调用由本体暂停边界拒绝，不接平台。
  png=base64.b64encode(Path('agent_runtime/tests/synthetic.png').read_bytes()).decode()
  message('current','当前会话中文正文\n第二段长内容 '+('中文长文本。'*80),[dict(type='image',inline=png,mime='image/png')])
  for i in range(24):app.dsh.request('job_notice',session=row['session_id'],job='synthetic-'+str(i),data={'status':'complete','summary':'分页合成通知 '+str(i)})
  archived=app.control.configure_scope('bot','group','a-archived','test',False)
  with app.db.transaction() as c:c.execute('INSERT INTO archived_scopes VALUES(?)',(archived['scope'],))
  app.control.configure_scope('bot','private','empty','test',False)
  app.control.configure_scope('history-bot','group','old','test',False)
  query=dict(bot_id='bot',scope_type='group',scope_id='g',session=row['session_id'],limit='100')
  before=view(app,query);assert before['tool_names'];calls=len(provider.calls);opened=set(app.opened)
  app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];console=[]
   page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda m:console.append(m.text) if m.type=='error' else None)
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');assert page.title()=='PersonaWeaver · 管理台'
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('link',name='Session history',exact=True).click()
   expect(page.get_by_label('历史 session',exact=True)).to_have_value(row['session_id'])
   page.get_by_text('辅助：当前有效上下文与全部原生事件',exact=True).click()
   a=page.locator('section[aria-label="有效上下文"]')
   b=page.locator('section[aria-label="全部事件"]')
   expect(a).to_contain_text('当前会话中文正文');expect(a).to_contain_text('当前活跃会话与本页持久边界一致')
   a.locator('img').first.scroll_into_view_if_needed();expect(a.locator('img').first).to_be_visible()
   assert a.locator('img').first.evaluate('(img)=>img.complete && img.naturalWidth>0')
   expect(b).to_contain_text('工具调用');expect(b).to_contain_text('send_group_message');expect(page.locator('#main > [aria-busy]')).to_have_attribute('aria-busy','false')
   assert page.get_by_role('button',name='列出历史 epoch / 提取子会话').count()==0
   # 两个分区独立分页，各自遍历到终点，再回到首页；边界和序号不重复。
   for part,prefix,total in [(a,'上下文',before['context']['total']),(b,'事件',before['boundary'])]:
    seen=[]
    while True:
     seen+=part.locator('article h3').all_text_contents()
     next_button=part.get_by_role('button',name=prefix+'下一页',exact=True)
     if next_button.is_disabled():break
     with page.expect_response(lambda r:'/api/history?' in r.url and 'session=' in r.url):next_button.click()
     expect(page.locator('#main > [aria-busy]')).to_have_attribute('aria-busy','false')
    assert len(seen)==len(set(seen))==total,(prefix,len(seen),total)
    while not part.get_by_role('button',name=prefix+'上一页',exact=True).is_disabled():
     with page.expect_response(lambda r:'/api/history?' in r.url and 'session=' in r.url):part.get_by_role('button',name=prefix+'上一页',exact=True).click()
     expect(page.locator('#main > [aria-busy]')).to_have_attribute('aria-busy','false')
   page.get_by_role('button',name='B · 全部事件',exact=True).click();page.screenshot(path='/tmp/pw-p5-t17-history-events.png');page.evaluate('window.scrollTo(0,0)');page.screenshot(path='/tmp/pw-p5-t17-history-desktop.png');page.set_viewport_size({'width':390,'height':844});page.get_by_role('button',name='A · 有效上下文',exact=True).click();page.screenshot(path='/tmp/pw-p5-t17-history-mobile.png');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.set_viewport_size({'width':1440,'height':1000})
   page.get_by_label('历史 session',exact=True).select_option(old);expect(a).to_contain_text('历史 epoch 正文');expect(a).not_to_contain_text('当前会话中文正文')
   # 请求返回顺序故意颠倒：旧选择请求不得覆盖后选的空scope。
   held=[]
   def delay(route):
    if 'session='+row['session_id'] in route.request.url:held.append(route)
    else:route.continue_()
   page.route('**/api/history?**',delay);page.get_by_label('历史 session',exact=True).select_option(row['session_id'])
   expect(page.locator('#main')).to_contain_text('正在加载上下文与事件')
   select_scope(page,'历史','bot','private','empty');expect(page.locator('#main')).to_contain_text('此会话尚无持久日志')
   for route in held:route.fulfill(status=200,content_type='application/json',body=json.dumps(before))
   page.unroute('**/api/history?**',delay);expect(a).not_to_contain_text('当前会话中文正文')
   # 可见自动错误 + 显式重试，再次自动成功。
   def fail(route):route.fulfill(status=503,content_type='application/json',body='{"error":"synthetic_read_failure"}')
   page.route('**/api/history?**',fail);select_scope(page,'历史','bot','group','g');expect(page.locator('#main')).to_contain_text('synthetic_read_failure');page.unroute('**/api/history?**',fail)
   page.get_by_role('button',name='刷新会话与历史边界 / 重试').click();expect(a).to_contain_text('当前会话中文正文')
   select_scope(page,'历史','history-bot','group','old');expect(page.locator('#main')).to_contain_text('历史身份');expect(page.locator('#main')).to_contain_text('此会话尚无持久日志')
   select_scope(page,'历史','bot','group','a-archived');expect(page.locator('#main')).to_contain_text('历史身份');expect(page.locator('#main')).to_contain_text('此会话尚无持久日志')
   def empty_catalog(route):route.fulfill(status=200,content_type='application/json',body=json.dumps(dict(bot_id='empty-bot',bots=['empty-bot'],scopes=[])))
   page.route('**/api/overview',empty_catalog);page.get_by_role('button',name='刷新可选范围',exact=True).click();expect(page.get_by_label('历史作用域',exact=True)).to_be_disabled();expect(page.locator('#main')).to_contain_text('暂无可显示的会话');page.unroute('**/api/overview',empty_catalog)
   assert not errors,errors
   assert not [x for x in console if '503 (Service Unavailable)' not in x],console
   assert not page.locator('vite-error-overlay').count()
   browser.close()
  after=view(app,query);assert after['events']==before['events'];assert after['context']['items']==before['context']['items'];assert len(provider.calls)==calls;assert app.opened==opened
  print(f'history browser PASS {time.monotonic()-started:.2f}s: auto current/history/scope, independent complete pages, image, race, error/retry, empty, desktop/mobile; native log unchanged, zero new model calls/agents')
 finally:app.close();provider.shutdown();provider.server_close()
