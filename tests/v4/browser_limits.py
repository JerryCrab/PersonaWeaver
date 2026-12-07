import os
"""T17 后台：已有320000/1600配置显式升级，验证单位/联动校验/保存与实际磁盘。"""
import copy,json,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.personaweaver.config import DEFAULT
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
with tempfile.TemporaryDirectory() as root:
 old=copy.deepcopy(DEFAULT)
 for key in ('execution','media','transport'):old.pop(key)
 old['model'].pop('max_output_tokens');old['model'].update(context_window=320000,max_tokens=1600,id='synthetic',base_url='http://127.0.0.1:9/v1');old['rotation'].pop('target_tokens')
 old['web']['port']=0;old['permissions']['master_accounts']=['master']
 Path(root,'config.json').write_text(json.dumps(old));app=Application(root)
 try:
  salt='12'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  scope=app.control.configure_scope('bot','group','g','test',False);persona=app.personas.get('bot');app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
   page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('link',name='连接与配置',exact=False).click()
   field=lambda name:page.locator('[data-setting="'+name+'"]')
   def fill(name,value):field(name).fill(str(value));field(name).blur()
   expect(field('model.context_window')).to_have_value('320000');expect(field('model.max_tokens')).to_have_value('1600');expect(field('execution.extract_output_tokens')).to_have_value('1600')
   fill('model.context_window',1048576);fill('model.max_tokens',8192)
   page.on('dialog',lambda d:d.accept())
   with page.expect_response(lambda r:'/api/control' in r.url and r.request.method=='POST') as response:page.get_by_role('button',name='明确重置会话并切换模型',exact=True).click()
   assert response.value.status==200;expect(field('model.context_window')).to_have_value('1048576')
   assert app.control.scope(scope['scope'])['session_id']!=scope['session_id'];assert app.personas.get('bot')==persona
   fill('rotation.target_tokens',2048);page.get_by_role('button',name='保存配置',exact=True).click();expect(page.get_by_role('status')).to_contain_text('至少剩余512')
   values={'rotation.target_tokens':320000,'rotation.soft_percent':75,'rotation.hard_percent':90,'rotation.reserve_tokens':8192,'rotation.media_bytes':25165824,'execution.extract_output_tokens':32768,'execution.summary_output_tokens':16384,'media.single_image_bytes':16777216,'media.message_image_bytes':25165824,'media.download_timeout_seconds':30}
   for key,value in values.items():fill(key,value)
   # body边界是完整JSON而不是原图合计，必须留base64余量。
   fill('media.request_body_bytes',25165824)
   with page.expect_response(lambda r:'/api/config' in r.url and r.request.method=='PUT') as invalid:page.get_by_role('button',name='保存配置',exact=True).click()
   assert invalid.value.status==422;expect(page.get_by_role('status')).to_contain_text('base64')
   fill('media.request_body_bytes',41943040)
   with page.expect_response(lambda r:'/api/config' in r.url and r.request.method=='PUT') as saved:page.get_by_role('button',name='保存配置',exact=True).click()
   assert saved.value.status==200;expect(page.get_by_role('status')).to_contain_text('配置已保存')
   expect(field('rotation.target_tokens')).to_have_value('320000');assert app.config.get()['execution']['extract_output_tokens']==32768
   disk=json.loads(Path(root,'config.json').read_text());assert disk['media']['request_body_bytes']==41943040;assert disk['model']['context_window']==1048576
   page.get_by_role('group',name='阶段输出与期限',exact=True).scroll_into_view_if_needed();page.screenshot(path='/tmp/pw-p5-t17-limits-desktop.png')
   page.set_viewport_size({'width':390,'height':844});page.get_by_role('group',name='原图与请求体',exact=True).scroll_into_view_if_needed();page.screenshot(path='/tmp/pw-p5-t17-limits-mobile.png')
   # 拒绝配置产生预期422 console网络消息；其余console/pageerror必须为空。
   assert not [e for e in errors if '422 (Unprocessable Entity)' not in e],errors
   assert app.dsh is None and app.napcat is None and app.host is None
   browser.close();print('T17 browser PASS: legacy values retained -> explicit 1M switch -> cross-budget rejection -> grouped staged/media save and disk; desktop/mobile; no model/platform connections')
 finally:app.close()
