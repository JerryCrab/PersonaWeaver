"""Browser plugin not available; targeted host-time rendering in remote-zone Playwright."""
import json,os,tempfile,threading
from urllib.parse import urlencode
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.tests.v4.test_runtime import Provider,NODE
from DeepSeekRP.tests.v4.test_t32 import host_zone
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository

with host_zone('Asia/Kathmandu'), tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{'PW_TEST_KEY':'synthetic'}):
 provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[];provider.only_internal=True
 threading.Thread(target=provider.serve_forever,daemon=True).start();app=Application(root,NODE)
 try:
  cfg=app.config.snapshot();v=cfg['value'];v['web']['port']=0;v['permissions']['master_accounts']=['master'];v['napcat']['bot_id']='bot';v['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');app.config.update(v,cfg['revision'])
  salt='14'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master')
  row=app.control.configure_scope('bot','group','g','test',True)
  app.control.accept(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='time-message',timestamp='2026-01-01T20:30:00Z',text='合成时间页面',segments=[]),'test');app._drain(row['scope'])
  assert app.control.status()['inputs'][0]['status']=='complete'
  # Isolated legacy fixture: persist UTC periods using the pre-T32 input projection.
  # This temporary app is the only history written; browsing must not rewrite it.
  legacy={'marker':'R32-1 legacy event','period':{'start':'2026-01-01T20:30:00Z','end':'2026-01-01T20:30:00Z'},'dates':{'period':{'start':'2026-01-01','end':'2026-01-01T20:30:00'}},'positions':{'start':0,'end':17},'text':'literal 2026-01-01T20:30:00Z'}
  with patch('DeepSeekRP.personaweaver.time_display.project',side_effect=lambda value:value):
   app.dsh.request('job_notice',session=row['session_id'],job='legacy-period',data=legacy)
  app.control.accept(dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='legacy-read',text='读取合成旧记录',segments=[]),'test');app._drain(row['scope'])
  from DeepSeekRP.personaweaver.request_evidence import view,body
  query=dict(bot_id='bot',scope_type='group',scope_id='g',session=row['session_id'])
  old_request=view(app,query)['items'][0];old_raw=body(app,old_request['body_hash']);assert '2026-01-01T20:30:00Z' in old_raw and 'R32-1 legacy event' in old_raw
  app.personas.get('bot')
  with app.db.transaction() as c:c.execute("UPDATE persona_structures SET created_at='2026-01-01T20:30:00Z'")
  frozen=app.dsh.request('session_history',session=row['session_id'],limit=100)
  calls=len(provider.calls);app.start()
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(timezone_id='America/Los_Angeles',viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   polls=[];page.on('request',lambda request:polls.append(request.headers) if '/api/requests?' in request.url and 'events_after=' in request.url else None)
   page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
   url=f'http://127.0.0.1:{app.web.server_port}';page.goto(url);assert page.title()=='PersonaWeaver · 管理台'
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   page.get_by_role('link',name='Session history',exact=True).click();expect(page.get_by_label('历史 session',exact=True)).to_have_value(row['session_id'])
   page.get_by_text('辅助：当前有效上下文与全部原生事件',exact=True).click()
   context=page.locator('section[aria-label="有效上下文"]');expect(context).to_contain_text('2026-01-02T02:15:00+05:45')
   legacy_card=context.locator('article.history-card').filter(has_text='R32-1 legacy event').first
   readable=legacy_card.locator('.history-fields').first
   expect(readable).to_contain_text('2026-01-02T02:15:00+05:45');expect(readable).to_contain_text('2026-01-01T20:30:00（时区未记录，未转换）');expect(readable).to_contain_text('literal 2026-01-01T20:30:00Z')
   assert readable.inner_text().count('2026-01-02T02:15:00+05:45')==2
   # Open the real captured old request through the normal management UI.
   request_card=page.locator('.request-card').first
   request_card.locator('details[data-section="input"] > summary').click()
   old_view=request_card.locator('details[data-section="input"] article.card').filter(has_text='R32-1 legacy event').first
   expect(old_view).to_contain_text('2026-01-02T02:15:00+05:45');expect(old_view).to_contain_text('2026-01-01T20:30:00（时区未记录，未转换）')
   assert old_view.inner_text().count('2026-01-02T02:15:00+05:45')==2
   expect(old_view).to_contain_text('literal 2026-01-01T20:30:00Z')
   for element in (readable,old_view):
    assert '17' in element.inner_text() and '2026-01-01' in element.inner_text()
   raw_detail=page.request.get(url+'/api/requests?'+urlencode({**query,'request':old_request['id']})).json()
   assert raw_detail['raw']==old_raw and '_pw_time_display' not in raw_detail
   assert body(app,old_request['body_hash'])==old_raw
   # Polling must also request the sidecar, independent of details/history API calls.
   assert request_card.locator('p').first.inner_text().split(' · ')[0].endswith('+05:45')
   meta=page.locator('.history-meta').first;expect(meta).to_contain_text('+05:45')
   assert page.evaluate('Intl.DateTimeFormat().resolvedOptions().timeZone')=='America/Los_Angeles'
   old_view.scroll_into_view_if_needed()
   evidence=Path(os.environ.get('PW_TEST_EVIDENCE','/tmp/pw-t32-browser'));evidence.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(evidence/'history-desktop.png'))
   page.goto(url+'/#persona');page.get_by_label('人格机器人').select_option('bot');page.get_by_role('button',name='查看人格',exact=True).click();page.get_by_role('button',name='查看全部人格版本、差异与演化记录').click()
   record=page.locator('details').filter(has=page.locator('summary',has_text='版本 1 ·')).first;record.locator('summary').click();expect(record).to_contain_text('2026-01-02T02:15:00+05:45')
   # A raw API consumer/export still receives the original timestamp, no UI projection mutation.
   raw=page.request.get(url+'/api/persona/history?bot_id=bot').json();assert raw['versions'][0]['created_at']=='2026-01-01T20:30:00Z';assert '_pw_time_display' not in raw
   page.set_viewport_size({'width':390,'height':844});expect(record).to_contain_text('+05:45');page.screenshot(path=str(evidence/'persona-mobile.png'))
   assert not errors,errors;assert len(provider.calls)==calls
   assert polls and all(h.get('x-pw-display-time')=='1' for h in polls)
   after=app.dsh.request('session_history',session=row['session_id'],limit=100)
   assert frozen['events']==after['events'] and frozen['context']['items']==after['context']['items']
   browser.close()
  print('PASS: host Asia/Kathmandu, browser America/Los_Angeles; chat/history/persona times +05:45, legacy UTC period history/request readable views agree, raw API/artifact unchanged, no extra model request; desktop/mobile; console/page errors 0')
 finally:app.close();provider.shutdown();provider.server_close()
