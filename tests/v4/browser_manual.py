import os
from DeepSeekRP.tests.v4.browser_scope import select_scope
import tempfile, json
from playwright.sync_api import sync_playwright, expect
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
with tempfile.TemporaryDirectory() as root:
 app=Application(root)
 cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master'];app.config.update(cfg['value'],cfg['revision'])
 salt='02'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
 app.control.configure_scope('bot','group','g','test',True)
 app.memory.apply(('bot','group','g'),'event','event',0,{'period_start':'2026-01-01','period_end':'2026-01-02','summary':'synthetic memory'},'first')
 app.start()
 try:
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');
   with page.expect_response(lambda r:'/api/auth/login' in r.url) as logged:page.get_by_role('button',name='登录',exact=True).click()
   csrf=logged.value.json()['csrf']
   expect(page.get_by_text('budget_no_snapshot_manual_reset',exact=False)).to_be_visible()
   def denied(path,method,body):return page.evaluate('async ([path,method,body,csrf])=>(await fetch(path,{method,headers:{"Content-Type":"application/json","X-CSRF-Token":csrf},body:JSON.stringify(body)})).status',[path,method,body,csrf])
   assert denied('/api/memory','PUT',{})==404
   for action in ('clear_person_profile','clear_scope_memory'):assert denied('/api/control','POST',{'action':action})==422
   assert app.memory.read(('bot','group','g'),'event','event')['revision']==1
   page.get_by_role('link',name='记忆',exact=False).click();expect(page.get_by_role('heading',name='记忆浏览',exact=True)).to_be_visible()
   select_scope(page,'记忆','bot','group','g');
   with page.expect_response(lambda r:'/api/memory?' in r.url) as listed:page.get_by_role('button',name='浏览记忆',exact=True).click()
   assert listed.value.status==200,listed.value.text()
   assert len(listed.value.json()['items'])==1,listed.value.text()
   page.get_by_role('button',name='查看内容',exact=True).click()
   assert page.get_by_label('记忆类型').locator('option').evaluate_all('(nodes)=>nodes.map(n=>n.value)')==['event','profile','knowledge']
   expect(page.get_by_label('编辑记忆 JSON')).to_have_count(0)
   expect(page.get_by_role('button',name='删除当前记忆')).to_have_count(0)
   page.get_by_role('button',name='查看事件历史版本').click();expect(page.locator('.detail')).to_contain_text('synthetic memory')
   select_scope(page,'维护','bot','group','g')
   with page.expect_download() as download:page.get_by_role('button',name='导出本域全部记忆 JSON').click()
   assert download.value.suggested_filename=='memories.json'
   from pathlib import Path
   exported=json.loads(Path(download.value.path()).read_text());assert exported['schema']==12 and 'event_memories' in exported['tables']
   assert not any(name.startswith('event_memories_') for name in exported['tables'])
   page.on('dialog',lambda d:d.accept());page.get_by_role('button',name='重置当前上下文',exact=True).click();expect(page.get_by_label('当前 generation（自动读取）')).to_have_value('2')
   expect(page.get_by_role('button',name='清空本域记忆与历史',exact=True)).to_have_count(0)
   page.get_by_role('button',name='浏览记忆',exact=True).click();expect(page.get_by_role('article').get_by_text('synthetic memory',exact=True)).to_be_visible()
   assert not errors,errors
   print('manual browser PASS: read/history/download/reset retains memory; removed writers absent; page errors 0')
   browser.close()
 finally:app.close()
