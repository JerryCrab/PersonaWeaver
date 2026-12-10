import os
from DeepSeekRP.tests.v4.browser_scope import select_scope
"""真实 Chromium 验证正式参数/Prompt/history 页面；只用本机合成服务。"""
import json
import tempfile
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.tests.v4.test_runtime import Provider,NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository

with tempfile.TemporaryDirectory() as root,patch.dict('os.environ',{'PW_TEST_KEY':'synthetic'}):
 provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];provider.only_internal=True
 threading.Thread(target=provider.serve_forever,daemon=True).start();app=Application(root,NODE)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master'];cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');app.config.update(cfg['value'],cfg['revision'])
  salt='12'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  scope=app.control.configure_scope('bot','group','g','test',True)
  app.control.accept(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m1',text='history browser synthetic',segments=[]),'test');app._drain(scope['scope']);app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   assert page.title()=='PersonaWeaver · 管理台';expect(page.get_by_label('图片缓存与退场')).to_contain_text('退场恢复不会重新描述或重发群消息');page.screenshot(path='/tmp/pw-v402-media-overview.png')
   page.get_by_role('link',name='连接与配置',exact=False).click();page.locator('[data-setting="media.describe_threshold"]').fill('4');page.locator('[data-setting="media.describe_threshold"]').blur();expect(page.locator('[data-setting="media.cache_bytes"]')).to_have_value('268435456');page.locator('[data-setting="recall.limit"]').fill('7');page.locator('[data-setting="recall.limit"]').blur();page.get_by_role('button',name='保存配置',exact=True).click();expect(page.locator('#notice')).to_contain_text('配置已保存',timeout=20000);assert app.config.get()['recall']['limit']==7;assert app.config.get()['media']['describe_threshold']==4
   expect(page.locator('[data-setting="recall.limit"]')).to_have_value('7');page.screenshot(path='/tmp/pw-p5-config-desktop.png');page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-p5-config-mobile.png');page.set_viewport_size({'width':1440,'height':1000})
   page.get_by_role('link',name='集中 Prompt',exact=True).click();page.get_by_label('reminder',exact=True).fill('浏览器模板新版本');
   with page.expect_response(lambda r:'/api/prompts' in r.url and r.request.method=='PUT') as saved:page.get_by_role('button',name='保存 reminder',exact=True).click()
   assert saved.value.status==200
   expect(page.get_by_label('reminder',exact=True)).to_have_value('浏览器模板新版本');assert app.prompts.current('reminder')=='浏览器模板新版本'
   expect(page.locator('#main')).to_contain_text('对照v4.0.3工具合同审查');assert app.prompts.current('reminder')=='浏览器模板新版本'
   calls=len(provider.calls);page.get_by_role('link',name='Session history',exact=True).click();select_scope(page,'历史','bot','group','g');expect(page.get_by_label('历史 session')).to_have_value(scope['session_id']);page.get_by_text('辅助：当前有效上下文与全部原生事件',exact=True).click();expect(page.locator('#main')).to_contain_text('内部输出（非群发送）');expect(page.locator('#main')).to_contain_text('history browser synthetic');assert len(provider.calls)==calls
   with page.expect_download() as d:page.get_by_role('button',name='导出本页原生历史 JSON').click()
   exported=json.loads(open(d.value.path()).read());assert exported['boundary']>0 and exported['events'];page.screenshot(path='/tmp/pw-p5-history.png');assert not errors,errors
   browser.close();print('P5 browser PASS: grouped parameter persisted, prompt CAS editor, native history/export with zero new requests; desktop/mobile, pageerror=0')
 finally:app.close();provider.shutdown();provider.server_close()
