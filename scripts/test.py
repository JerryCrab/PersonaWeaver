"""默认快速回归；完整发布门槛必须显式 full。不会提交或推送代码。"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
# 显式白名单：纯逻辑、真实SQLite、权限/CAS/合同；不得启动dsh/Provider/平台。
FAST=[
 'tests.v4.test_t32.PresentationTests',
 'tests.v4.test_v403.EvolutionTests',
 'tests.v4.test_v402',
 'tests.v4.test_decks',
 'tests.v4.test_r402_failure_links',
 'tests.v4.test_v401',
 'tests.v4.test_p6',
 'tests.v4.test_storage.StorageTests',
 'tests.v4.test_p2.RecallTests',
 'tests.v4.test_p3.JobTests',
 'tests.v4.test_p4_persona.PersonaTests',
 'tests.v4.test_p5_overview.OverviewTests',
 'tests.v4.test_p5_limits.ConfigurationLimitsTests',
 'tests.v4.test_t10.ContractTests',
 'tests.v4.test_admin_host.AdminHostTests.test_web_auth_csrf_and_no_command_route',
]
BROWSERS=['manual','t6','p2','p3','notifications','p5','overview','limits','history','v401']

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('layer',nargs='?',choices=['fast','full'],default='fast');args=parser.parse_args()
 os.chdir(ROOT);sys.path.insert(0,str(ROOT.parent))
 os.environ['PYTHONPATH']=str(ROOT.parent)
 env=dict(os.environ)
 env.setdefault('DSH_SOURCE',str(ROOT.parent/'.deps/deepseek-harness'))
 pinned=ROOT.parent/'.tools/node-v24.22.3-linux-x64/bin'
 env['PATH']=str(pinned)+os.pathsep+env.get('PATH','')
 node=shutil.which('node',path=env['PATH'])
 started=time.monotonic()
 def run(command):
  print('+ '+' '.join(map(str,command)),flush=True);subprocess.run(list(map(str,command)),check=True,env=env)
 if args.layer=='fast':
  suite=unittest.defaultTestLoader.loadTestsFromNames(['DeepSeekRP.'+name for name in FAST])
  suite.addTests(unittest.defaultTestLoader.loadTestsFromNames([
   'DeepSeekRP.agent_runtime.tests.test_semantics',
   *['DeepSeekRP.agent_runtime.tests.test_contracts.'+name for name in ('Contracts','RecoveryContracts','OneBotSocketContract')],
 ]))
  # 防止后续增加慢测试却悄悄污染默认层；不改变任何业务断言。
  with patch('DeepSeekRP.personaweaver.dsh.DshManager.__init__',side_effect=AssertionError('fast layer must not launch dsh; move integration to full')):
   if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():return 1
  run([node,'--import','./agent_runtime/node_modules/tsx/dist/loader.mjs','--test','agent_runtime/tests/budget-pure.test.ts','agent_runtime/tests/history.test.ts','agent_runtime/tests/request-evidence.test.ts','agent_runtime/tests/chat-payload.test.ts'])
 else:
  run([sys.executable,'-m','unittest','discover','-s','tests','-v'])
  run([sys.executable,'-m','unittest','discover','-s','agent_runtime/tests','-p','test_*.py','-v'])
  run([node,'--import','./agent_runtime/node_modules/tsx/dist/loader.mjs','--test',*sorted(ROOT.glob('agent_runtime/tests/*.test.ts'))])
  for name in BROWSERS:run([sys.executable,'-m','DeepSeekRP.tests.v4.browser_'+name])
  run([sys.executable,'scripts/package.py']);run([sys.executable,'tests/v4/check_artifacts.py'])
  # -m会预先导入源码DeepSeekRP包；直接执行脚本才能验证解包制品的独立导入。
  run([sys.executable,'tests/v4/package_e2e.py'])
 run([node,str(ROOT.parent/'.deps/deepseek-harness/node_modules/typescript/bin/tsc'),'-p','agent_runtime/tsconfig.json'])
 run(['git','diff','--check'])
 print(f'{args.layer} PASS · {time.monotonic()-started:.2f}s',flush=True)
 return 0

if __name__=='__main__':raise SystemExit(main())
