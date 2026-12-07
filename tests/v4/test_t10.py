"""T10: synthetic schema fixtures and real local adapter wires; no runtime data."""
import asyncio
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import websockets
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.storage import Database, Conflict
from DeepSeekRP.personaweaver.migrate import migrate, clean
from DeepSeekRP.personaweaver.memory_contract import CONTRACT, validate_operation, prompt_contract
from DeepSeekRP.personaweaver.recall import retrieve
from DeepSeekRP.adapters.napcat.client import NapCatClient
from DeepSeekRP.personaweaver.host import HostServer
from DeepSeekRP.adapters.olivos.thin import ThinBridge
from DeepSeekRP.tests.v4.test_runtime import NODE


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        with patch.object(Application,'_schedule',lambda self:None):self.app=Application(self.tmp.name,NODE)
        self.addCleanup(self.app.close)
        cfg=self.app.config.snapshot();cfg['value']['enabled']=True;self.app.config.update(cfg['value'],cfg['revision'])
        self.row=self.app.control.configure_scope('b','group','g','napcat',True);self.session=self.row['session_id']
        self.app.recall.plan(self.session)
        self.sent=[]
    def run_async(self,coro):return asyncio.run_coroutine_threadsafe(coro,self.app.loop).result(10)
    def napcat(self,fail_at=0,unknown_at=0,reset_at=0):
        async def handler(ws):
            async for raw in ws:
                data=json.loads(raw);self.sent.append(data);n=len(self.sent)
                if n==unknown_at:await ws.close();break
                if n==reset_at:
                    with self.app.db.transaction() as c:c.execute('UPDATE scopes SET session_id=?,generation=generation+1 WHERE scope=?',('replaced',self.row['scope']))
                await ws.send(json.dumps({'echo':data['echo'],'status':'failed' if n==fail_at else 'ok','retcode':1 if n==fail_at else 0,'data':{'message_id':'sent'+str(n)}}))
        async def start():
            server=await websockets.serve(handler,'127.0.0.1',0)
            self.app.napcat=NapCatClient(dict(url=f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}',bot_id='b'),'',lambda *a:None)
            task=asyncio.create_task(self.app.napcat.run())
            for _ in range(200):
                if self.app.napcat.socket:break
                await asyncio.sleep(.01)
            return server,task
        server,task=self.run_async(start())
        async def stop():
            await self.app.napcat.close();await task;server.close();await server.wait_closed()
        self.addCleanup(lambda:self.run_async(stop()))
    def test_napcat_order_validation_receipts_retry_and_cold(self):
        self.napcat(fail_at=2)
        with self.assertRaises(ValueError):self.app.send(self.session,{'messages':[{'text':'one'},{'text':''}]},'invalid')
        self.assertEqual(self.sent,[])
        args={'messages':[{'text':'one','reply_to_message_id':'quoted','responding_to_ids':['input']},{'text':'two'},{'text':'three'}]}
        result=self.app.send(self.session,args,'batch')
        self.assertEqual(result['status'],'partial');self.assertEqual([x['status'] for x in result['items']],['confirmed','failed','cancelled'])
        self.assertEqual(self.sent[0]['params']['message'],[{'type':'reply','data':{'id':'quoted'}},{'type':'text','data':{'text':'one'}}])
        self.assertEqual(self.app.send(self.session,args,'batch'),result)
        from DeepSeekRP.personaweaver.control import ControlRepository
        ControlRepository(Database(self.app.db.path)).recover()
        self.assertEqual(self.app.send(self.session,args,'batch'),result);self.assertEqual(len(self.sent),2)
        with self.assertRaises(Conflict):self.app.send(self.session,{'messages':[{'text':'different'}]},'batch')
    def test_napcat_unknown_no_replay_and_reset_cancels_remaining(self):
        self.napcat(unknown_at=1)
        args={'messages':[{'text':'one'},{'text':'two'}]}
        result=self.app.send(self.session,args,'unknown');self.assertEqual([x['status'] for x in result['items']],['unknown','cancelled'])
        self.app.control.recover();self.assertEqual(self.app.send(self.session,args,'unknown'),result);self.assertEqual(len(self.sent),1)
    def test_concurrent_duplicate_returns_in_progress_without_resending(self):
        import threading
        self.napcat();entered=threading.Event();release=threading.Event();original=self.app._send_one
        def blocked(*args):entered.set();release.wait(5);return original(*args)
        args={'messages':[{'text':'one'},{'text':'two'}]};results=[]
        with patch.object(self.app,'_send_one',side_effect=blocked):
            worker=threading.Thread(target=lambda:results.append(self.app.send(self.session,args,'concurrent')));worker.start()
            try:
                self.assertTrue(entered.wait(3));self.assertEqual(self.app.send(self.session,args,'concurrent')['status'],'in_progress');self.assertEqual(len(self.sent),0)
            finally:release.set();worker.join(10)
        self.assertEqual(results[0]['status'],'confirmed');self.assertEqual(len(self.sent),2)

    def test_single_batch_operation_conflicts_and_process_crash(self):
        self.napcat()
        self.app.send(self.session,{'text':'one'},'single')
        with self.assertRaises(Conflict):self.app.send(self.session,{'messages':[{'text':'one'}]},'single')
        self.app.send(self.session,{'messages':[{'text':'two'}]},'batch')
        with self.assertRaises(Conflict):self.app.send(self.session,{'text':'two'},'batch')
        import subprocess,sys,os
        # Separate killed process: first receipt durable, second dispatched without receipt, third not started.
        code="""
import os,sys
from unittest.mock import patch
from DeepSeekRP.personaweaver.runtime import Application
with patch.object(Application,'_schedule',lambda self:None):app=Application(sys.argv[1])
r=app.control.configure_scope('b','group','g','test',True)
def send(session,args,operation):
 app.control.prepare_delivery(session,operation,args)
 if args['text']=='two':os._exit(17)
 return app.control.settle_delivery(operation,{'status':'confirmed','message_id':'first'})
app._send_one=send
app.send(r['session_id'],{'messages':[{'text':'one'},{'text':'two'},{'text':'three'}]},'crash')
"""
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(subprocess.run([sys.executable,'-c',code,root],env=os.environ.copy()).returncode,17)
            with patch.object(Application,'_schedule',lambda self:None):recovered=Application(root)
            try:
                session=recovered.control.status()['scopes'][0]['session_id']
                with patch.object(recovered,'_send_one',side_effect=AssertionError('must not replay')):
                    result=recovered.send(session,{'messages':[{'text':'one'},{'text':'two'},{'text':'three'}]},'crash')
                self.assertEqual([x['status'] for x in result['items']],['confirmed','unknown','cancelled'])
            finally:recovered.close()

    def test_reset_and_forbid(self):
        self.napcat(reset_at=1)
        args={'messages':[{'text':'one'},{'text':'two'}]}
        result=self.app.send(self.session,args,'reset');self.assertEqual([x['status'] for x in result['items']],['confirmed','cancelled']);self.assertEqual(len(self.sent),1)
        self.app.control.configure_scope('b','group','g','napcat',True,True)
        self.assertEqual(self.app.send('replaced',args,'forbid')['status'],'failed');self.assertEqual(len(self.sent),1)
    def test_implicit_association_only_running_input(self):
        self.napcat()
        for ident in ('current','queued'):
            self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id=ident,segments=[],mentions=['b']),'napcat')
        self.app.control.claim(self.row['scope'])
        result=self.app.send(self.session,{'messages':[{'text':'one'},{'text':'two'}]},'plain')
        self.assertTrue(result['all_confirmed'])
        self.assertEqual({x['message_id']:x['status'] for x in self.app.control.status()['obligations']},{'current':'confirmed','queued':'pending'})
        self.app.send(self.session,{'text':'single'},'single');self.assertEqual(len(self.sent),3)
    def test_real_dsh_batch_optional_fields_require_and_cold(self):self.wire_batch(False)

    def test_real_dsh_unknown_require_no_reminder(self):self.wire_batch(True)

    def wire_batch(self,unknown):
        import os,threading
        from http.server import ThreadingHTTPServer
        from DeepSeekRP.tests.v4.test_runtime import Provider
        self.napcat(unknown_at=1 if unknown else 0)
        provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[]
        provider.send_arguments={'messages':[{'text':'one'},{'text':'two'}]}
        threading.Thread(target=provider.serve_forever,daemon=True).start()
        self.addCleanup(provider.server_close);self.addCleanup(provider.shutdown)
        env=patch.dict(os.environ,{'PW_TEST_KEY':'synthetic'});env.start();self.addCleanup(env.stop)
        cfg=self.app.config.snapshot();cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic');self.app.config.update(cfg['value'],cfg['revision'])
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='m1',text='synthetic',segments=[],mentions=['b']),'napcat')
        self.app._drain(self.row['scope'])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
        obligation=self.app.control.status()['obligations'][0];self.assertEqual((obligation['status'],obligation['reminders']),('unknown' if unknown else 'confirmed',0))
        self.assertEqual(len(self.sent),1 if unknown else 2)
        tools=json.loads(Path('agent_runtime/contracts/product-tools.json').read_text())
        for wire in provider.calls:self.assertEqual(wire['tools'],[dict(type='function',**t) for t in sorted(tools,key=lambda t:t['name'])])
        output=next(x for request in provider.calls for x in request['input'] if x.get('type')=='function_call_output')
        receipt=json.loads(output['output']);self.assertEqual(receipt['all_confirmed'],not unknown);self.assertEqual(len(receipt['items']),2)
        self.app.dsh.close();self.app.opened.clear()
        self.app._ensure_dsh().request('open',session=self.session,resume=True);self.app.opened.add(self.session)
        self.app.control.recover()
        self.assertEqual(self.app.send(self.session,provider.send_arguments,receipt['batch_id']),receipt);self.assertEqual(len(self.sent),1 if unknown else 2)

    def test_olivos_batch_host_unknown_partial_and_ledger_restart(self):
        self.app.control.configure_scope('b','group','g','olivos',True)
        self.app.host=HostServer(0,'test',lambda *a:None);self.run_async(self.app.host.start())
        sent=[]
        def sender(*args):
            sent.append(args)
            if len(sent)==2:raise OSError('synthetic host failure after dispatch')
        client=ThinBridge('b',sender,f'ws://127.0.0.1:{self.app.host.port}','test',self.tmp.name+'/ledger')
        try:
            for _ in range(200):
                if client.generation:break
                time.sleep(.01)
            args={'messages':[{'text':'one','reply_to_message_id':'quoted','responding_to_ids':['input']},{'text':'two'},{'text':'three'}]}
            result=self.app.send(self.session,args,'host');self.assertEqual([x['status'] for x in result['items']],['unknown','unknown','cancelled'])
            self.assertTrue(result['items'][0]['host_accepted']);self.assertFalse(result['items'][1]['host_accepted']);self.assertFalse(result['all_confirmed'])
            self.assertEqual(sent[0][2],'[OP:reply,id=quoted]one');self.assertNotIn('at',sent[0][2])
            self.assertEqual(self.app.send(self.session,args,'host'),result)
            client.close();client=ThinBridge('b',sender,f'ws://127.0.0.1:{self.app.host.port}','test',self.tmp.name+'/ledger')
            for _ in range(200):
                if client.generation:break
                time.sleep(.01)
            self.app.control.recover();self.assertEqual(self.app.send(self.session,args,'host'),result)
            for index in (0,1):
                item=result['items'][index]
                self.run_async(self.app.host.send(dict(bot_id='b',scope_type='group',scope_id='g'),args['messages'][index],item['delivery_id']))
            self.assertEqual(len(sent),2)
        finally:client.close()


class ContractTests(unittest.TestCase):
    def test_all_examples_and_generated_schema(self):
        for example in CONTRACT['examples']:
            validate_operation(example)
            from DeepSeekRP.personaweaver.memory_contract import external_operation
            self.assertIn(external_operation(example),prompt_contract(example['kind'])['examples'])
        tools=json.loads(Path('agent_runtime/contracts/product-tools.json').read_text())
        from DeepSeekRP.personaweaver.memory_contract import WRITE_TOOLS,write_schema,external_operation,normalize_write
        self.assertNotIn('apply_memory',[t['name'] for t in tools])
        for name,kind in WRITE_TOOLS.items():
            tool=next(t for t in tools if t['name']==name);self.assertEqual(tool['parameters'],write_schema(kind))
            self.assertIn(kind+' memory extraction stage',tool['description'])
            self.assertNotIn('oneOf',json.dumps(tool));self.assertNotIn('anyOf',json.dumps(tool))
            for example in CONTRACT['examples']:
                if example['kind']==kind:normalize_write(name,external_operation(example))
    def test_split_external_schema_rejects_cross_kind_shapes_and_action_misuse(self):
        from DeepSeekRP.personaweaver.memory_contract import WRITE_TOOLS,normalize_write,external_operation
        for tool,kind in WRITE_TOOLS.items():
            example=next(x for x in CONTRACT['examples'] if x['kind']==kind and 'action' not in x['value'])
            args=external_operation(example)
            invalid=[{**args,'kind':kind},{**args,'expected_revision':True},{**args,'value':{}},
                     {**args,'action':'delete'},{**args,'sources':[]},{'id':args['id'],'expected_revision':0}]
            if kind!='event':invalid.append({**args,'action':'merge'})
            else:invalid.append({**args,'action':'merge','sources':[]})
            for value in invalid:
                with self.subTest(tool=tool,value=value),self.assertRaises(ValueError):normalize_write(tool,value)
            normalize_write(tool,dict(id=args['id'],expected_revision=1,action='delete'))

    def test_invalid_each_kind_action_limits_and_types(self):
        examples={e['kind']:e for e in CONTRACT['examples'] if 'action' not in e['value']}
        invalid=[]
        for kind,base in examples.items():
            for field,value in [('expected_revision',True),('id',''),('kind','short')]:invalid.append({**base,field:value})
            invalid.extend([{**base,'value':{**base['value'],'extra':True}}, {**base,'value':{'action':'delete','entries':[]}}, {**base,'value':{'action':'invent'}}])
        event=examples['event'];profile=examples['profile'];knowledge=examples['knowledge']
        invalid += [{**event,'value':{**event['value'],'summary':'x'*8001}}, {**event,'value':{**event['value'],'period_end':'bad'}}, {**profile,'value':{'entries':[{'category':'alias','basis':'self_report','text':'x'*41}]}}, {**profile,'value':{'entries':[{'category':'preference','basis':'self_report','text':'x'}]*11}}, {**knowledge,'value':{'entries':[{'category':'term_definition','basis':'self_report','text':'x'}]}}, {**knowledge,'id':'other'}, {**event,'value':{**event['value'],'entries':[{'source_refs':['x']}]}}]
        for value in invalid:
            with self.subTest(value=value),self.assertRaises(ValueError):validate_operation(value)


class MigrationTests(unittest.TestCase):
    def test_schema9_and10_collision_versions_outbox_retrieval_and_source_unchanged(self):
        for version in (9,10):
            with self.subTest(version=version),tempfile.TemporaryDirectory() as root:
                source=Path(root)/'source.sqlite';c=sqlite3.connect(source)
                c.executescript(Path(__file__).with_name(f'schema{version}.sql').read_text());c.execute("INSERT INTO schema_meta VALUES('schema_version',?)",(str(version),))
                # Populate all three memory families and real historical/operation shapes in each old schema.
                def insert(table,data):
                    columns={r[1] for r in c.execute(f'PRAGMA table_info({table})')};row={k:v for k,v in data.items() if k in columns}
                    c.execute(f'INSERT INTO {table}({",".join(row)}) VALUES({",".join("?" for _ in row)})',tuple(row.values()))
                scope=dict(bot_id='b',scope_type='group',scope_id='g')
                insert('person_profiles',dict(**scope,person_id='p',display_name='synthetic',revision=7,updated_at='now'))
                insert('profile_entries',dict(**scope,person_id='p',entry_id='profile-history',category='identity',text='preserved historical portrait',basis='self_report',status='revoked',in_current=0,source_message_ids_json='["synthetic"]',created_at='before',updated_at='now'))
                insert('person_memories_long_term',dict(**scope,person_id='legacy',display_name='Legacy',profile_keywords_json='[]',description='preserved legacy paragraph',source_event_keys_json='[]',first_seen_at='before',memory_updated_at='now',extractor_model='synthetic',extraction_status='complete'))
                insert('knowledge_memories',dict(**scope,revision=9,updated_at='now'))
                insert('knowledge_entries',dict(**scope,entry_id='knowledge-history',category='term_definition',text='retained definition',basis='definition',status='active',source_event_refs_json='[]',source_message_ids_json='[]',keywords_json='[]',created_at='before',updated_at='now'))
                for kind in ('short','long'):
                    insert('deletion_markers',dict(**scope,kind=kind,record_id='deleted-only',generation=4,created_at='now'))
                    insert('memory_operations',dict(**scope,operation_id='historic-'+kind,idempotency_key='key-'+kind,run_id='old-run',target_kind=kind,target_id='collision',expected_revision=2,committed_revision=3,op='apply',target_ids_json='["collision"]',new_ids_json='[]',source_refs_json='[]',reason='retained reason',input_fingerprint='old',result='committed' if kind=='short' else json.dumps({'id':'collision','revision':3,'source_refs':['removed']}),created_at='now'))
                originals=[]
                for kind in ('short','long'):
                    for ident in ('collision',kind+'-unique'):
                        row=dict(bot_id='b',scope_type='group',scope_id='g',event_id=ident,revision=3 if kind=='short' else 6,period_start='2026-01-01',period_end='2026-01-02',participants_json='["p"]',keywords_json='["演练"]',summary=kind+' 演练 '+ident,entries_json='[{"text":"preserved"}]',extraction_status='complete',created_at='created',updated_at='updated')
                        c.execute(f'INSERT INTO event_memories_{kind}_term({",".join(row)}) VALUES({",".join("?" for _ in row)})',tuple(row.values()));originals.append((kind,row))
                        for revision in ((1,2,3) if kind=='short' else (4,5,6)):
                            snapshot={**row,'revision':revision,'summary':kind+' history '+str(revision),'source_refs':['removed']}
                            c.execute('INSERT INTO event_versions VALUES(?,?,?,?,?,?,?,?)',('b','group','g',ident,revision,kind,json.dumps(snapshot),'history-time'))
                if version==10:
                    c.execute("INSERT INTO scopes VALUES('scope','b','qq','group','g','old-session',1,1,1,0,'test')")
                    c.execute("INSERT INTO jobs VALUES('job','scope','old-session',1,'all','{}','queued',NULL,NULL,'','now')")
                    c.execute("INSERT INTO recall_epochs(session_id,scope,epoch,generation) VALUES('old-session','scope',1,1)")
                    c.execute("INSERT INTO recall_loads VALUES('load','old-session','short:collision','short','collision',3,'digest',18,1,1,20,0,'active')")
                    c.execute("INSERT INTO extraction_tasks VALUES('job','old-child',1,1,0,'{}',1,'pending')")
                    c.execute("INSERT INTO extraction_stages VALUES('job',0,'event','pending',NULL)")
                    c.execute("INSERT INTO extraction_commits VALUES('old-commit','job','event','short','collision','digest','{}','now')")
                    for n,kind in enumerate(('short','long'),1):c.execute('INSERT INTO memory_changes VALUES(?,?,?,?,?,?,?,?,?)',(n,'b','group','g',kind,'collision',3,'op'+kind,'now'))
                c.commit();c.close();before=source.read_bytes()
                result=migrate(source,Path(root)/'new.sqlite');self.assertEqual(source.read_bytes(),before)
                with sqlite3.connect(result['backup']) as backup,sqlite3.connect(source) as original:self.assertEqual(list(backup.iterdump()),list(original.iterdump()))
                db=Database(Path(root)/'new.sqlite');mapped={(x['source_kind'],x['source_id']):x['event_id'] for x in result['event_id_mapping']}
                self.assertNotEqual(mapped['short','collision'],mapped['long','collision'])
                with db.transaction() as c:
                    self.assertEqual(c.execute('SELECT count(*) FROM event_versions').fetchone()[0],12)
                    for kind,row in originals:
                        target=mapped[kind,row['event_id']];current=dict(c.execute('SELECT * FROM event_memories WHERE event_id=?',(target,)).fetchone())
                        for k,v in row.items():self.assertEqual(current[k],target if k=='event_id' else v)
                        snapshots=[json.loads(r[0]) for r in c.execute('SELECT snapshot_json FROM event_versions WHERE event_id=? ORDER BY revision',(target,))]
                        self.assertEqual([x['summary'] for x in snapshots],[kind+' history '+str(n) for n in ((1,2,3) if kind=='short' else (4,5,6))])
                        self.assertTrue(all(x['event_id']==target and 'source_refs' not in x for x in snapshots))
                    self.assertEqual({r['id'] for r in retrieve(c,('b','group','g'),'演练')},{mapped[k,r['event_id']] for k,r in originals})
                    self.assertEqual(retrieve(c,('other','group','g'),'演练'),[])
                    self.assertFalse(c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'event_memories_%'").fetchall())
                    if version==10:
                        self.assertEqual(c.execute('SELECT status FROM jobs').fetchone()[0],'cancelled')
                        self.assertEqual(c.execute('SELECT enabled FROM scopes').fetchone()[0],0)
                        self.assertEqual(c.execute('SELECT count(*) FROM recall_epochs').fetchone()[0],0)
                        self.assertEqual(c.execute('SELECT count(*) FROM recall_loads').fetchone()[0],0)
                        self.assertEqual(c.execute('SELECT count(*) FROM extraction_tasks').fetchone()[0],0)
                        self.assertEqual(c.execute("SELECT count(*) FROM migration_archives WHERE table_name IN ('schema10:recall_loads','schema10:extraction_commits')").fetchone()[0],2)
                        self.assertEqual(c.execute('SELECT count(*) FROM epoch_blocks').fetchone()[0],1)
                        self.assertEqual({r[0] for r in c.execute('SELECT record_id FROM memory_changes')},{mapped['short','collision'],mapped['long','collision']})
                from DeepSeekRP.scripts.verify_migration import verify
                audit=verify(source);self.assertTrue(audit['all_preserved_columns_verified']);self.assertTrue(audit['source_files_unchanged'])
                with self.assertRaises(ValueError):Database(source)
