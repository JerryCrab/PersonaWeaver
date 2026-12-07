import os
"""T16 真实 Chromium：整批保存/权限移动/关联选择/历史只读/空列表。"""
import tempfile
from playwright.sync_api import sync_playwright,expect
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.overview import catalog,save
from DeepSeekRP.adapters.web.auth import password_hash
from DeepSeekRP.infrastructure.persistence.admin_repository import AdminRepository
from DeepSeekRP.tests.v4.browser_scope import select_scope
from DeepSeekRP.tests.v4.test_runtime import NODE

with tempfile.TemporaryDirectory() as directory:
 app=Application(directory,NODE)
 cfg=app.config.snapshot();cfg['value']['web']['port']=0;cfg['value']['permissions']['master_accounts']=['master'];app.config.update(cfg['value'],cfg['revision'])
 salt='13'*16;AdminRepository(app.db).save_account('admin',password_hash('synthetic-password',salt),salt,'master');app.start()
 try:
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.environ.get('PW_TEST_CHROMIUM'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];console=[]
   page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda m:console.append(m.text) if m.type=='error' else None)
   page.goto(f'http://127.0.0.1:{app.web.server_port}/');assert page.title()=='PersonaWeaver · 管理台'
   page.get_by_label('账号',exact=True).fill('admin');page.get_by_label('密码',exact=True).fill('synthetic-password');page.get_by_role('button',name='登录',exact=True).click()
   expect(page.get_by_label('连接状态摘要')).to_contain_text('NapCat：未连接');expect(page.get_by_label('连接状态摘要')).to_contain_text('OlivOS：尚无机器人连接')
   page.get_by_role('link',name='记忆',exact=False).click();expect(page.get_by_label('记忆机器人',exact=True)).to_be_disabled();expect(page.get_by_label('记忆作用域',exact=True)).to_be_disabled()
   page.get_by_role('link',name='总览与控制',exact=False).click();page.get_by_label('当前机器人 ID').fill('bot');page.get_by_label('当前机器人 ID').blur()
   page.get_by_label('管理员名单',exact=True).fill('master\nsecond')
   page.get_by_role('button',name='添加作用域',exact=True).click();page.get_by_role('button',name='添加作用域',exact=True).click()
   rows=page.locator('.scope-row');rows.nth(0).get_by_label('作用域 ID').fill('same');rows.nth(1).get_by_label('作用域 ID').fill('same');rows.nth(1).get_by_label('范围类型').select_option('private')
   page.on('dialog',lambda d:d.accept())
   with page.expect_response(lambda r:'/api/overview' in r.url and r.request.method=='PUT') as saved:page.get_by_role('button',name='统一保存机器人、作用域和管理员').click()
   assert saved.value.status==200,saved.value.text()
   expect(page.locator('.scope-row')).to_have_count(2);assert len(catalog(app)['scopes'])==2;assert app.config.get()['permissions']['master_accounts']==['master','second']
   page.screenshot(path='/tmp/pw-p5-t16-overview-desktop.png');page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/pw-p5-t16-overview-mobile.png');page.locator('.scope-row').first.scroll_into_view_if_needed();page.screenshot(path='/tmp/pw-p5-t16-scopes-mobile.png');page.set_viewport_size({'width':1440,'height':1000})
   row=page.locator('.scope-row').first;row.get_by_label('启用此域',exact=True).check();row.get_by_label('静默禁止发送',exact=True).uncheck();row.get_by_label('作用域 ID',exact=True).fill('changed-target');expect(row.get_by_label('启用此域',exact=True)).not_to_be_checked();expect(row.get_by_label('静默禁止发送',exact=True)).to_be_checked();row.get_by_label('作用域 ID',exact=True).fill('same')
   page.get_by_role('link',name='连接与配置',exact=False).click()
   expect(page.locator('[data-setting="permissions.master_accounts"]')).to_have_count(0);expect(page.locator('[data-setting="napcat.bot_id"]')).to_have_count(0)
   assert 'permissions' not in page.get_by_label('产品配置').input_value()
   for link,prefix in [('记忆','记忆'),('后台提取任务','任务'),('实际模型上下文','上下文'),('运行诊断','诊断'),('Session history','历史')]:
    page.get_by_role('link',name=link,exact=link!='记忆').click();select_scope(page,prefix,'bot','private','same');expect(page.get_by_label(prefix+'作用域',exact=True).locator('option')).to_have_count(2)
   # 服务端移除一项，旧页面刷新目录后只能作为明确历史选项读取。
   before=catalog(app);save(app,dict(username='admin',master_account='master'),dict(bot_id='bot',scopes=[dict(scope_type='group',scope_id='same',adapter='olivos',enabled=False,silent=True)],master_accounts=['master','second'],revision=before['revision']))
   page.get_by_role('button',name='刷新可选范围',exact=True).click();expect(page.locator('#main')).to_contain_text('历史身份 / 已移除作用域')
   # history已自动加载；移除域仍可只读查看，无需旧的手动列出按钮。
   expect(page.get_by_role('button',name='列出历史 epoch / 提取子会话')).to_have_count(0)
   expect(page.get_by_label('历史 session').locator('option')).to_have_count(1)
   page.get_by_text('辅助：当前有效上下文与全部原生事件',exact=True).click()
   expect(page.locator('#main')).to_contain_text('此会话尚无持久日志')
   # 切换 bot 清空下级选择及旧结果；旧 bot 仍能读但不能受理新任务。
   page.get_by_role('link',name='总览与控制',exact=False).click();page.get_by_label('当前机器人 ID').fill('new-bot');page.get_by_label('当前机器人 ID').blur();page.get_by_role('button',name='添加作用域').click();page.get_by_label('作用域 ID',exact=True).fill('new-target')
   with page.expect_response(lambda r:'/api/overview' in r.url and r.request.method=='PUT') as saved:page.get_by_role('button',name='统一保存机器人、作用域和管理员').click()
   assert saved.value.status==200
   page.get_by_role('link',name='后台提取任务',exact=True).click();select_scope(page,'任务','bot','private','same')
   page.get_by_role('button',name='受理后台提取').click();expect(page.get_by_role('status')).to_contain_text('历史选项只读')
   page.get_by_label('任务机器人',exact=True).select_option('new-bot');expect(page.get_by_label('任务作用域',exact=True).locator('option')).to_have_count(1);expect(page.get_by_label('任务作用域',exact=True)).to_contain_text('new-target')
   expect(page.get_by_label('当前机器人 ID')).to_have_count(0);page.screenshot(path='/tmp/pw-p5-t16-selectors.png');assert not errors,errors;assert not console,console;assert app.dsh is None
   browser.close();print('T16 browser PASS: identity/nonblank/console, batch CAS UI, permission relocation, readable connections, all selectors, empty state, removed history and cross-bot read-only; desktop1440x1000/mobile390x844; no model/platform calls')
 finally:app.close()
