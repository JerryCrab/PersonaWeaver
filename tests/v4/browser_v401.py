import os
"""v401受影响浏览器：合成HTTP，逐请求懒加载/手机/资产，不跑全场景。"""
import time,json,hashlib,base64
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.tests.v4.test_v401_wire import V401Wire
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
started=time.monotonic();fixture=V401Wire();fixture.setUp();app=fixture.app
try:
 fixture.message('b1','浏览器合成正文',[{'type':'text','data':{'text':'浏览器合成正文'}}])
 original=Path('agent_runtime/tests/synthetic.png').read_bytes()
 fixture.message('b2','下一轮合成正文T21后文',[{'type':'text','data':{'text':'下一轮合成正文'}},{'type':'image','inline':base64.b64encode(original).decode(),'mime':'image/png'},{'type':'text','text':'T21后文'}])
 with app.db.transaction() as c:
  latest=c.execute('SELECT id FROM model_requests ORDER BY rowid DESC LIMIT 1').fetchone()[0]
  c.execute("UPDATE model_requests SET status='sending',output_json=? WHERE id=?",(json.dumps(dict(output='STREAM_INITIAL',streaming=True)),latest))
 empty=app.control.configure_scope('bot','private','empty','test',False)
 cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master'];app.config.update(cfg['value'],cfg['revision']);salt='15'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master');app.start();calls=len(fixture.provider.calls)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None);requests=[];page.on('request',lambda r:requests.append(r.url))
  page.goto(f'http://127.0.0.1:{app.web.server_port}/');assert page.title()=='PersonaWeaver · 管理台';page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click();page.get_by_role('link',name='Session history',exact=True).click();panel=page.get_by_label('逐次请求观察',exact=True);expect(panel).to_contain_text('本session累计实际调用 2');expect(panel).to_contain_text('当前有效上下文占用');assert not any('request=' in x for x in requests)
  panel.locator('.request-card summary').filter(has_text='查看本次完整输入原文').first.click();expect(panel).to_contain_text('下一轮合成正文');expect(panel).to_contain_text('逐条不是独立账单');page.screenshot(path='/tmp/pw-v401-history-desktop.png');page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-v401-history-mobile.png');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
  input_view=panel.locator('.request-card').first.locator('details[data-section=input]')
  expect(input_view.get_by_text('下一轮合成正文',exact=True)).to_have_count(1)
  expect(input_view.get_by_text('T21后文',exact=True)).to_have_count(1)
  preview=panel.locator('.request-card').first.locator('p').filter(has_text='输入新增/变化').filter(has_text='下一轮合成正文').first
  expect(preview).to_contain_text('[图片]');expect(preview).to_contain_text('T21后文')
  input_view.get_by_text('按需查看原图（视觉token为保守估算）',exact=True).click()
  expect(input_view.locator('img')).to_be_visible()
  assert base64.b64decode(input_view.locator('img').get_attribute('src').split(',',1)[1])==original
  page.set_viewport_size({'width':1440,'height':1000})
  current=panel.locator('.request-card').first;full=current.locator('[data-full-output]');expect(full).to_have_text('STREAM_INITIAL')
  events=current.locator('details[data-section=events]');events.locator('summary').first.click();expect(events).to_have_attribute('open','')
  full.scroll_into_view_if_needed();reading_y=page.evaluate('window.scrollY')
  from DeepSeekRP.personaweaver.request_evidence import record
  record(app,fixture.row['session_id'],dict(phase='end',streaming=True,output_append='_STREAM_NEXT😀',output_offset=len('STREAM_INITIAL')),latest)
  expect(full).to_have_text('STREAM_INITIAL_STREAM_NEXT😀',timeout=7000)
  assert abs(page.evaluate('window.scrollY')-reading_y)<5
  assert current.locator('details[data-section=input]').get_attribute('open') is not None
  expect(events).to_have_attribute('open','')
  events.locator('summary').first.click();expect(events).not_to_have_attribute('open','')
  app.dsh.request('job_notice',session=fixture.row['session_id'],job='browser-notice',data={'status':'complete','summary':'LIVE_SYSTEM_EVENT'})
  record(app,fixture.row['session_id'],dict(phase='end',completed=True,output_append='_FINAL',output_offset=len('STREAM_INITIAL_STREAM_NEXT')+2),latest)
  expect(full).to_have_text('STREAM_INITIAL_STREAM_NEXT😀_FINAL',timeout=7000)
  expect(current).to_contain_text('已完成');expect(events).not_to_have_attribute('open','');events.locator('summary').first.click();expect(events).to_have_attribute('open','');expect(events).to_contain_text('LIVE_SYSTEM_EVENT',timeout=7000)
  # 输入不可变制品仅首次展开读取；轮询仅请求output_only，不再下载base64。
  assert sum('request=' in x and 'output_only=' not in x for x in requests)==1,requests
  files={f:hashlib.sha256(f.read_bytes()).hexdigest() for f in (app.root/'dsh').rglob('*') if f.is_file()}
  page.wait_for_timeout(2200)
  assert files=={f:hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
  full.scroll_into_view_if_needed();page.screenshot(path='/tmp/pw-v401-t20-live-desktop.png');page.set_viewport_size({'width':390,'height':844});full.scroll_into_view_if_needed();page.screenshot(path='/tmp/pw-v401-t20-live-mobile.png');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
  page.get_by_role('link',name='配置与提示资产',exact=True).click();page.get_by_role('button',name='导出选中分区 JSON',exact=True).click();expect(page.get_by_label('资产 JSON',exact=True)).not_to_have_value('');page.get_by_role('button',name='校验并预览差异',exact=True).click();expect(page.locator('#main')).to_contain_text('确认应用已预览分区');page.get_by_label('配置',exact=True).uncheck();page.get_by_role('button',name='校验并预览差异',exact=True).click();page.get_by_role('button',name='确认应用已预览分区',exact=True).click();expect(page.locator('#notice')).to_contain_text('complete');assert app.personas.get('bot')['revision']==2
  page.screenshot(path='/tmp/pw-v401-assets-mobile.png');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.get_by_role('link',name='Session history',exact=True).click();expect(page.get_by_label('逐次请求观察')).to_contain_text('本session累计实际调用 2');page.get_by_label('历史作用域',exact=True).select_option(empty['scope']);expect(page.get_by_label('逐次请求观察')).to_contain_text('尚无逐次请求证据');expect(page.get_by_label('逐次请求观察')).not_to_contain_text('浏览器合成正文');assert not errors,errors;assert len(fixture.provider.calls)==calls;browser.close()
 print(f'v401 browser PASS {time.monotonic()-started:.2f}s; desktop/mobile, no observation model calls; Browser plugin not available, existing Playwright')
finally:fixture.tearDown()
