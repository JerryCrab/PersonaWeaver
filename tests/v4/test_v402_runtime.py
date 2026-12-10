"""Real production driver + synthetic HTTP provider, temporary state only."""
import base64
import json
import hashlib
import re
import unittest
from unittest.mock import patch
from DeepSeekRP.personaweaver.budgets import reserve
from pathlib import Path
from DeepSeekRP.tests.v4 import test_p3_runtime as fixtures
from DeepSeekRP.personaweaver.media_status import status


class MediaRuntimeTests(unittest.TestCase):
    setUp=fixtures.P3RuntimeTests.setUp
    message=fixtures.P3RuntimeTests.message

    def test_describe_read_fork_rotation_and_registered_cache_collection(self):
        ids=[];read_requested=False
        def probe(body,task,position,name,args):
            nonlocal read_requested
            if task:return name,args
            for ident in re.findall(r'\[image:(img_[a-f0-9]+)\]',json.dumps(body)):
                if ident not in ids:ids.append(ident)
            self.provider.response_text='\n'.join('[image:'+ident+'] 合成可见图片内容' for ident in ids)
            if read_requested and 'read_image' not in [m.get('name') for m in body['input'] if m.get('type')=='function_call']:
                return 'read_image',dict(image_id=ids[0])
            return name,args
        self.provider.tool_probe=probe
        raw=Path('agent_runtime/tests/synthetic.png').read_bytes()
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='images',text='合成四图',segments=[dict(type='image',inline=base64.b64encode(raw).decode(),mime='image/png') for _ in range(4)]),'test')
        self.app._drain(self.row['scope'])
        self.assertEqual(self.app.control.status()['inputs'][0]['status'],'complete')
        self.assertEqual(len(ids),4)
        journal=status(self.app);self.assertEqual(journal['sessions'][0]['batches'][0]['status'],'retained')
        self.assertGreater(journal['cache_bytes'],0)
        context=self.app.dsh.request('context',session=self.session)
        self.assertEqual(context['media']['count'],0)
        before=len(self.provider.calls);read_requested=True;self.message('读取第一张')
        subsequent=self.provider.calls[before:]
        self.assertNotIn('input_image',json.dumps(subsequent[0]))
        self.assertIn('input_image',json.dumps(subsequent[1]))
        self.assertEqual(self.app.dsh.request('context',session=self.session)['media']['count'],0)
        # Measure the real placeholder-only context: default budget does not rotate.
        metrics=self.app.dsh.request('context',session=self.session)
        self.assertEqual(metrics['media']['count'],0)
        self.assertIsNone(self.app.rotations.pressure(self.row,metrics))
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM rotations').fetchone()[0],0)
        # The same actual context exceeds a smaller soft budget, below its hard budget.
        cfg=self.app.config.get();cfg['rotation']['target_tokens']=int((metrics['measurement']['totalTokens']+reserve(cfg))/0.8)
        with patch.object(self.app.config,'get',return_value=cfg):self.assertIsNone(self.app.rotations.pressure(self.row,metrics))
        with self.app.db.transaction(read_only=True) as c:
            rotation=c.execute('SELECT * FROM rotations WHERE old_session=?',(self.session,)).fetchone()
            self.assertIsNotNone(rotation);job=rotation['job_id']
        # The extraction fork must inherit placeholders even though the user-node
        # replacement was appended after its original turn/end boundary.
        before=len(self.provider.calls)
        self.app.jobs.run(job)
        self.assertEqual(self.app.jobs.get(job)['status'],'complete',self.app.jobs.get(job))
        self.assertNotIn('input_image',json.dumps(self.provider.calls[before:]))
        cache_before=status(self.app)['cache_bytes']
        originals=list((self.app.root/'dsh').rglob(hashlib.sha256(raw).hexdigest()))
        self.assertTrue(originals)
        self.assertTrue(all(p.read_bytes()==raw for p in originals))
        request=self.app.dsh.request
        def fail_verify(method,**args):
            if method=='verify_seed':raise RuntimeError('synthetic_switch_failure')
            return request(method,**args)
        with patch.object(self.app.dsh,'request',side_effect=fail_verify):
            with self.assertRaisesRegex(RuntimeError,'synthetic_switch_failure'):self.app.rotations.run(job)
        self.app.collect_media()
        self.assertEqual(self.app.control.scope(self.row['scope'])['session_id'],self.session)
        self.assertEqual(status(self.app)['cache_bytes'],cache_before)
        self.assertTrue(all(p.exists() and p.read_bytes()==raw for p in originals))
        self.assertFalse(next(s for s in status(self.app)['sessions'] if s['session_id']==self.session)['released'])
        self.app.rotations.retry(job)
        self.app.rotations.run(job)
        current=self.app.control.scope(self.row['scope'])
        self.assertNotEqual(current['session_id'],self.session)
        journal=status(self.app);self.assertEqual(journal['cache_bytes'],0)
        self.assertEqual(journal['cleanup'][0]['status'],'complete')
        with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)

        # Explicit manual reset installs a fresh native epoch before collection;
        # it also retires a small (non-described) image without any model replay.
        self.session=current['session_id']
        self.app.control.accept(dict(bot_id='b',scope_type='group',scope_id='g',sender_id='p',message_id='small',text='合成单图',segments=[dict(type='image',inline=base64.b64encode(raw).decode(),mime='image/png')]),'test')
        self.app._drain(self.row['scope']);self.assertGreater(status(self.app)['cache_bytes'],0)
        before=len(self.provider.calls)
        from DeepSeekRP.personaweaver.config_switch import reset_scope
        with self.app.db.transaction() as c:reset_scope(c,self.row['scope'],'synthetic_manual_reset')
        self.app.collect_media()
        self.assertEqual(status(self.app)['cache_bytes'],0)
        self.assertEqual(len(self.provider.calls),before)

class DeckRuntimeTests(unittest.TestCase):
    setUp=fixtures.P3RuntimeTests.setUp
    message=fixtures.P3RuntimeTests.message

    def test_default_deck_description_on_actual_wire(self):
        self.message('有哪些可用牌堆')
        tool=next(t for t in self.provider.calls[0]['tools'] if t['name']=='draw_cards')
        self.assertIn('塔罗牌',tool['description'])
        self.assertIn('22张塔罗大阿卡纳',tool['description'])
        self.assertIn('"count": 22',tool['description'])
        self.assertNotIn('愚者',tool['description'])

    def test_custom_plain_deck_through_real_driver_synthetic_responses(self):
        from DeepSeekRP.personaweaver.runtime import Application
        from DeepSeekRP.tests.v4.test_decks import ordinary
        from DeepSeekRP.tests.v4.test_runtime import NODE
        self.app.close()
        catalog=ordinary(30);catalog['decks'][0]['description']='用于每天的观察与创作练习'
        catalog['decks'].append(dict(deck_id='extra',name='补充牌堆',cards=[dict(card_id='one',name='一',text='牌面不进入工具描述')]))
        (Path(self.tmp.name)/'decks.json').write_text(json.dumps(catalog))
        self.app=Application(self.tmp.name,NODE);self.addCleanup(self.app.close)
        # Editing the file after Application startup must not change the tool catalog.
        (Path(self.tmp.name)/'decks.json').write_text(json.dumps(ordinary(1)))
        def probe(body,task,position,name,args):
            calls=[m for m in body['input'] if m.get('type')=='function_call' and m.get('name')=='draw_cards']
            return ('draw_cards',dict(deck_name='daily',count=30)) if not calls else (name,args)
        self.provider.tool_probe=probe
        self.message('从自定义普通牌堆抽取30张')
        self.assertEqual(len(self.provider.calls),2)
        tool=next(t for t in self.provider.calls[0]['tools'] if t['name']=='draw_cards')
        for text in ['每日灵感','用于每天的观察与创作练习','灵感','daily','"count": 30','补充牌堆','未提供说明']:
            self.assertIn(text,tool['description'])
        self.assertNotIn('塔罗牌',tool['description'])
        self.assertNotIn('观察提示0',tool['description'])
        schema=tool['parameters'];self.assertNotIn('enum',schema['properties']['deck_name']);self.assertNotIn('maximum',schema['properties']['count'])
        output=next(m for m in self.provider.calls[1]['input'] if m.get('type')=='function_call_output')
        result=json.loads(output['output']);self.assertEqual(result['deck_id'],'daily')
        self.assertEqual(len({c['card_id'] for c in result['cards']}),30)
        self.assertTrue(all('text' in c and 'orientation' not in c for c in result['cards']))
        with self.app.db.transaction(read_only=True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM card_draws').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)
