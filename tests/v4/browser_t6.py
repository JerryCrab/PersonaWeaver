from DeepSeekRP.tests.v4.browser_scope import select_scope
"""Actual UI + production dsh + local provider, no real model/platform requests."""
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
from DeepSeekRP.tests.v4.test_runtime import Provider, NODE
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository

with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{'PW_TEST_KEY':'synthetic-secret-not-for-export'}):
 provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];provider.only_internal=True
 worker=threading.Thread(target=provider.serve_forever,daemon=True);worker.start()
 app=Application(root,NODE)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master']
  cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic')
  app.config.update(cfg['value'],cfg['revision'])
  salt='02'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  scope=app.control.configure_scope('bot','group','g','test',True)
  app.memory.apply(('bot','group','g'),'profile','person',0,{'display_name':'Synthetic Person','entries':[{'entry_id':'one','category':'identity','text':'private profile','basis':'self_report'}]},'first')
  message=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m',text='private chat must not be exported',segments=[])
  app.control.accept(message,'test');app._drain(scope['scope']);app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
   page.goto(f'http://127.0.0.1:{app.web.server_port}/')
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('link',name='机器人核心人格',exact=True).click()
   page.get_by_label('人格机器人').select_option('bot');page.get_by_role('button',name='查看人格',exact=True).click()
   expect(page.get_by_text('已保存版本 1',exact=False)).to_be_visible()
   page.get_by_label('姓名',exact=True).fill('浏览器新名字')
   page.get_by_label('自定义字段名').fill('外貌');page.get_by_role('button',name='添加自定义字段',exact=True).click()
   page.get_by_label('外貌',exact=True).fill('合成自定义字段')
   page.get_by_role('button',name='保存人格新版本',exact=True).click()
   expect(page.get_by_text('已保存版本 2',exact=False)).to_be_visible()
   assert app.personas.get('bot')['value']['外貌']=='合成自定义字段'
   assert '浏览器新名字' not in app.personas.freeze(scope['session_id'],'bot')['rendered']
   page.screenshot(path='/tmp/pw-p4-persona-desktop.png')
   page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-p4-persona-mobile.png');page.set_viewport_size({'width':1440,'height':1000})
   page.get_by_role('link',name='连接与配置',exact=False).click()
   editor=page.get_by_label('产品配置');value=json.loads(editor.input_value());value['model']['id']='browser-model';editor.fill(json.dumps(value))
   page.get_by_role('button',name='明确重置会话并切换模型').click()
   expect(page.get_by_role('status')).to_contain_text('配置已切换',timeout=20000)
   assert app.control.scope(scope['scope'])['generation']==2
   app.control.accept({**message,'message_id':'after'},'test');app._drain(scope['scope'])
   assert provider.calls[-1]['model']=='browser-model'
   assert '浏览器新名字' in json.dumps(provider.calls[-1]['input'][0],ensure_ascii=False)
   page.get_by_role('link',name='记忆',exact=False).click()
   select_scope(page,'记忆','bot','group','g');page.get_by_label('记忆类型').select_option('profile')
   page.get_by_role('button',name='浏览记忆',exact=True).click();page.get_by_role('button',name='查看内容',exact=True).click()
   expect(page.get_by_role('button',name='清理本域此人物画像并重置上下文')).to_have_count(0)
   expect(page.locator('.detail')).to_contain_text('private profile')
   page.get_by_role('link',name='运行诊断',exact=True).click();select_scope(page,'诊断','bot','group','g')
   page.get_by_role('button',name='查看运行诊断').click();expect(page.locator('pre')).to_contain_text('assistant/message')
   with page.expect_download() as downloaded:page.get_by_role('button',name='导出当前页诊断 JSON').click()
   exported=open(downloaded.value.path()).read()
   assert 'private chat must not be exported' not in exported and 'synthetic-secret-not-for-export' not in exported
   assert 'browser-model' in exported
   page.screenshot(path='/tmp/pw-t6-desktop.png');page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-t6-mobile.png')
   assert not errors,errors
   print('P4 persona + T6 browser PASS: explicit config switch, real new dsh config, profile read-only, diagnostics view/download; page errors 0; desktop/mobile')
   browser.close()
 finally:
  app.close();provider.shutdown();provider.server_close();worker.join()
