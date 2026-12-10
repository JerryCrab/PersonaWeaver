"""Re-run after scripts/package.py: verify all zip entries, source hashes and isolated startup."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

root=Path(__file__).resolve().parents[2]
node=os.environ.get('PW_TEST_NODE', 'node')
for path in sorted((Path(os.environ.get('PW_ARTIFACT_DIR',root/'dist'))).glob('personaweaver-*.zip')):
    with zipfile.ZipFile(path) as archive:
        data=json.loads(archive.read('DeepSeekRP/manifest.json'));manifest=data['files'];assert data['license']=='GPL-3.0-only' and 'LICENSE' in manifest
        assert archive.read('DeepSeekRP/LICENSE')==(root/'LICENSE').read_bytes()
        assert data['schema']==12 and data['context_format']==5 and data['persona_evolution_feature']==1 and data['memory_media_feature']=='v402-1'
        assert set(archive.namelist())=={'DeepSeekRP/'+x for x in manifest}|{'DeepSeekRP/manifest.json'}
        for name,expected in manifest.items():
            assert hashlib.sha256(archive.read('DeepSeekRP/'+name)).hexdigest()==expected
            if name!='agent_runtime/package.json':assert hashlib.sha256((root/name).read_bytes()).hexdigest()==expected
            else:assert json.loads(archive.read('DeepSeekRP/'+name))=={'name':'@personaweaver/agent','version':'4.0.3','private':True,'type':'module','license':'GPL-3.0-only','engines':{'node':'24.22.3'}}
            assert not any(x in name.split('/') for x in ('tests','evidence','experiments','launcher','__pycache__'))
        print(path.name,len(manifest),hashlib.sha256(path.read_bytes()).hexdigest())
with tempfile.TemporaryDirectory(prefix='pw-t10-unpack-') as directory:
    with zipfile.ZipFile(Path(os.environ.get('PW_ARTIFACT_DIR',root/'dist'))/'personaweaver-core.zip') as archive:archive.extractall(directory)
    app=Path(directory)/'DeepSeekRP'
    assert (app/'personaweaver/decks.json').exists() and (app/'personaweaver/decks.schema.json').exists()
    import tomllib
    assert tomllib.loads((app/'pyproject.toml').read_text())['project']['license']=='GPL-3.0-only'
    assert (app/'LICENSE').read_bytes()==(root/'LICENSE').read_bytes()
    assert (app/'personaweaver/memory_contract.json').exists() and (app/'docs/tool_contracts.md').exists()
    tools=json.loads((app/'agent_runtime/contracts/product-tools.json').read_text())
    assert [t['name'] for t in tools]==['send_group_message','request_memory_update','read_memory',
        'apply_event_memory','apply_profile_memory','apply_knowledge_memory','complete_memory_stage','read_image','draw_cards','apply_persona_evolution']
    for kind in ('event','profile','knowledge'):
        tool=next(t for t in tools if t['name']==f'apply_{kind}_memory')
        assert f'Only callable in the {kind} memory extraction stage' in tool['description']
        assert 'Main sessions and all other stages MUST NOT call' in tool['description']
        assert 'kind' not in tool['parameters']['properties']
        assert all(token not in json.dumps(tool['parameters']) for token in ('"oneOf"','"anyOf"','"if"'))
    assert len(list((app/'docs').glob('*.md')))==len([p for p in (root/'docs').glob('*.md') if p.name!='AGENTS.md'])
    env=dict(os.environ,PYTHONPATH=directory,DSH_SOURCE=os.environ.get('DSH_SOURCE',str(root.parent/'.deps/deepseek-harness')))
    subprocess.run([sys.executable,'-m','DeepSeekRP.personaweaver','--data-dir',directory+'/data','init'],cwd=directory,env=env,check=True)
    subprocess.run([node,'scripts/setup-production.mjs'],cwd=app/'agent_runtime',env=env,check=True)
    with sqlite3.connect(directory+'/data/memory.sqlite') as db:
        assert db.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]=='12'
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {'event_memories','send_batches','send_batch_items','delivery_receipts','delivery_associations','event_migration_map','extraction_tasks','bot_personas','epoch_personas','conversation_summaries','rotations','scope_pressure','input_continuations','persona_structures','persona_evolutions','persona_import_archives'}<=tables
        assert not any(name.startswith('event_memories_') for name in tables)
    code="""
import urllib.request
from DeepSeekRP.personaweaver.runtime import Application
app=Application('isolated-serve')
try:
 cfg=app.config.snapshot();cfg['value']['web']['port']=0;app.config.update(cfg['value'],cfg['revision'])
 app.start()
 with urllib.request.urlopen('http://127.0.0.1:'+str(app.web.server_port)+'/') as reply:
  assert reply.status==200 and 'PersonaWeaver' in reply.read().decode()
 # 实际服务解包后的所有JS入口，防止拆模块后只有磁盘文件却未进STATIC白名单。
 from DeepSeekRP.adapters.web.server import STATIC
 for name in STATIC:
  if name.endswith('.js'):
   with urllib.request.urlopen('http://127.0.0.1:'+str(app.web.server_port)+'/'+name) as reply:
    assert reply.status==200 and reply.read(),name
 old=app.personas.get('synthetic-bot');new=app.personas.save('synthetic-bot',{**old['value'],'性格':['合成制品编辑']},old['revision'])
 restored=app.personas.rollback('synthetic-bot',old['revision'],new['revision'])
 assert restored['revision']==3 and restored['structure']['sections']==old['structure']['sections']
 assert len(app.personas.versions('synthetic-bot')['versions'])==3
 assert app.dsh is None and app.napcat is None and not app.config.get()['enabled']
finally:app.close()
"""
    subprocess.run([sys.executable,'-c',code],cwd=directory,env=env,check=True)
    print('Isolated unpack CLI + actual local web startup, schema12, ten concrete tools, JSON schema/docs and pinned runtime/source PASS')
    custom_code='''
import json
from pathlib import Path
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.cards import load_decks
assert len(load_decks('absent-default-root')['decks'][0]['cards'])==22
root=Path('isolated-decks');root.mkdir()
value={'schema_version':1,'decks':[{'deck_id':'ordinary','name':'Packaged ordinary','cards':[{'card_id':str(i),'name':'card '+str(i),'text':'synthetic text '+str(i)} for i in range(25)]}]}
path=root/'decks.json';path.write_text(json.dumps(value));before=path.read_bytes()
app=Application(root)
try:
 scope=app.control.configure_scope('b','group','g','test',True);session=scope['session_id'];args={'deck_name':'ordinary','count':25}
 first=app.tool(session,'draw_cards',args,'packaged-operation')
 assert len({c['card_id'] for c in first['cards']})==25
 assert all('text' in c and 'orientation' not in c for c in first['cards'])
finally:app.close()
assert path.read_bytes()==before
value['decks'][0]['deck_id']='replacement';value['decks'][0]['cards']=value['decks'][0]['cards'][:1];path.write_text(json.dumps(value));changed=path.read_bytes()
app=Application(root)
try:
 assert app.tool(session,'draw_cards',args,'packaged-operation')==first
 assert app.tool(session,'draw_cards',{'deck_name':'replacement','count':1},'new-operation')['deck_id']=='replacement'
 assert path.read_bytes()==changed
finally:app.close()
print('Isolated packaged defaults/custom 25-card deck/restart/receipt/license PASS')
'''
    subprocess.run([sys.executable,'-c',custom_code],cwd=directory,env=env,check=True)
