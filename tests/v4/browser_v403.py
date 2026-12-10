"""Browser plugin not available: targeted Playwright on synthetic local admin only."""
import os
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
from DeepSeekRP.tests.v4.browser_scope import select_scope

with tempfile.TemporaryDirectory() as root:
 app=Application(root)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['napcat']['bot_id']='bot';cfg['value']['permissions']['master_accounts']=['master'];app.config.update(cfg['value'],cfg['revision'])
  salt='12'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  row=app.control.configure_scope('bot','group','g','test',False)
  original=app.personas.get('bot');old_ids=next(s['entries'] for s in original['structure']['sections'] if s['name']=='性格')
  app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   url=f'http://127.0.0.1:{app.web.server_port}'
   assert page.request.get(url+'/api/persona/history?bot_id=bot').status==401
   page.goto(url);page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.goto(url+'/#persona');page.get_by_label('人格机器人').select_option('bot');page.get_by_role('button',name='查看人格',exact=True).click()
   page.get_by_label('性格 第1条',exact=True).fill('合成管理员修改')
   page.get_by_role('button',name='保存人格新版本',exact=True).click();expect(page.locator('#notice')).to_contain_text('人格已保存')
   current=app.personas.get('bot');assert current['revision']==2
   assert next(s['entries'] for s in current['structure']['sections'] if s['name']=='性格')[0]['id']==old_ids[0]['id']
   page.get_by_role('button',name='查看全部人格版本、差异与演化记录').click()
   first=page.locator('details').filter(has=page.locator('summary',has_text='版本 1 ·')).first
   first.locator('summary').click();first.get_by_role('button',name='预览回退到此版').click()
   page.get_by_role('button',name='确认回退并创建新版本').click();expect(page.locator('#notice')).to_contain_text('回退已创建递增新版本')
   restored=app.personas.get('bot');assert restored['revision']==3;assert restored['structure']['sections']==original['structure']['sections']
   page.get_by_role('button',name='查看全部人格版本、差异与演化记录').click();expect(page.locator('#main')).to_contain_text('版本 3 · rollback')
   Path('develop_logs/v403_evidence').mkdir(exist_ok=True)
   page.screenshot(path='develop_logs/v403_evidence/admin-desktop.png',full_page=True)
   page.set_viewport_size({'width':390,'height':844});page.screenshot(path='develop_logs/v403_evidence/admin-mobile.png',full_page=True)
   assert not errors,errors
   assert app.dsh is None
   browser.close();print('v403 browser PASS: authenticated history, stable edit ID, rollback preview/CAS new version, desktop/mobile, no model, pageerror=0')
 finally:app.close()
