import os
"""Real api.js notification lifetime with virtual time; Browser plugin not available."""
import json
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from DeepSeekRP.personaweaver.runtime import Application

with tempfile.TemporaryDirectory() as root:
 app=Application(root)
 cfg=app.config.snapshot();cfg['value']['web']['port']=0;app.config.update(cfg['value'],cfg['revision']);app.start()
 try:
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':1200,'height':800});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');assert page.title()=='PersonaWeaver · 管理台'
   expect(page.get_by_role('heading',name='登录管理台')).to_be_visible()
   page.evaluate("async()=>{window.testNotify=(await import('/api.js')).notify}")
   page.clock.install(time=1000);page.clock.pause_at(2000)
   states=[]
   def check(label,text,visible,error=False):
    state=page.locator('#notice').evaluate('(n)=>({text:n.textContent,hidden:n.hidden,error:n.classList.contains("error")})')
    states.append(dict(label=label,**state))
    Path('/tmp/pw-t13-notifications-states.json').write_text(json.dumps(states,ensure_ascii=False,indent=2))
    assert state==dict(text=text,hidden=not visible,error=error),(label,state)
   page.evaluate("testNotify('old')");page.clock.run_for(8000)
   page.evaluate("testNotify('new',true)");page.clock.run_for(1000)
   check('old deadline: new still has 8s','new',True,True)
   page.clock.run_for(7999);check('new at 8999ms','new',True,True)
   page.screenshot(path='/tmp/pw-t13-notification-visible.png')
   page.clock.run_for(1);check('new at 9000ms','new',False,True)
   page.evaluate("testNotify('reuse')");check('reuse after expiry','reuse',True)
   page.evaluate("testNotify('replace 1');testNotify('replace 2')")
   page.clock.run_for(8999);check('rapid replacement at 8999ms','replace 2',True)
   page.clock.run_for(1);check('rapid replacement at 9000ms','replace 2',False)
   assert not errors,errors
   print('notification browser PASS: old deadline cannot hide new; new visible for own 9000ms; expiry/reuse/rapid replacement/error class; pageerror 0')
   browser.close()
 finally:app.close()
