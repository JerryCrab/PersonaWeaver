"""Targeted real management UI, temporary DB; no provider or platform started."""
import os,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.prompts import DEFAULTS
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository

with tempfile.TemporaryDirectory() as root:
 app=Application(root)
 try:
  cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master'];app.config.update(cfg['value'],cfg['revision'])
  salt='14'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  with app.db.transaction() as c:c.execute("UPDATE prompt_versions SET text='旧安装默认' WHERE name='reminder' AND revision=1")
  app.prompts.save('reminder','自定义提醒',1)
  frozen=app.prompts.freeze('job:browser');epoch=app.prompts.freeze('epoch:browser')
  before=app.prompts.get();app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];puts=[]
   page.on('pageerror',lambda e:errors.append(str(e)))
   page.on('request',lambda r:puts.append(r.url) if r.method=='PUT' and '/api/prompts' in r.url else None)
   url=f'http://127.0.0.1:{app.web.server_port}'
   assert page.request.get(url+'/api/prompts').status in (401,403)
   page.goto(url);page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('link',name='集中 Prompt',exact=True).click()
   expect(page.get_by_role('button',name='恢复默认 ',exact=False)).to_have_count(len(DEFAULTS))
   expect(page.locator('#main')).to_contain_text('固定十工具')
   for name,text in DEFAULTS.items():
    button=page.get_by_role('button',name='恢复默认 '+name,exact=True);button.click();button.click()
    expect(page.get_by_label(name,exact=True)).to_have_value(text)
   assert not puts and app.prompts.get()==before
   edit=page.get_by_label('reminder',exact=True);edit.fill('未保存草稿')
   page.once('dialog',lambda d:d.dismiss());page.get_by_role('button',name='恢复默认 reminder',exact=True).click();expect(edit).to_have_value('未保存草稿')
   page.once('dialog',lambda d:d.accept());page.get_by_role('button',name='恢复默认 reminder',exact=True).click();expect(edit).to_have_value(DEFAULTS['reminder'])
   card=page.locator('section.card').filter(has=edit);expect(card).to_contain_text('已载入默认，点击保存后生效')
   assert app.prompts.current('reminder')=='自定义提醒' and not puts
   page.get_by_role('button',name='保存 reminder',exact=True).click()
   expect(page.locator('section.card').filter(has=page.get_by_label('reminder',exact=True))).to_contain_text('已保存版本 3')
   page.reload()
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('link',name='集中 Prompt',exact=True).click();expect(page.get_by_label('reminder',exact=True)).to_have_value(DEFAULTS['reminder'])
   # A concurrent server save must not be overwritten; failed save leaves the draft intact.
   app.prompts.save('reminder','并发编辑',3)
   edit=page.get_by_label('reminder',exact=True);edit.fill('保留冲突草稿')
   page.get_by_role('button',name='保存 reminder',exact=True).click();expect(page.locator('#notice')).to_contain_text('configuration_conflict');expect(edit).to_have_value('保留冲突草稿')
   assert app.prompts.current('reminder')=='并发编辑'
   assert app.prompts.freeze('job:browser')==frozen and app.prompts.freeze('epoch:browser')==epoch
   assert not errors,errors
   evidence=Path(os.environ.get('PW_TEST_EVIDENCE','/tmp/pw-t34-browser'));evidence.mkdir(parents=True,exist_ok=True)
   edit.scroll_into_view_if_needed();page.screenshot(path=str(evidence/'restore-desktop.png'))
   page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(evidence/'restore-mobile.png'))
   browser.close()
  print('PASS: all 20 defaults/buttons; current defaults differ from old revision1; repeated restore no writes; draft cancel/replace; save revision3/reload; CAS conflict retains draft; epoch/job frozen; unauth GET rejected; no model/platform')
 finally:app.close()
