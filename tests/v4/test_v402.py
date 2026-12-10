"""v4.0.2 synthetic domain regression; no provider or user data."""
import unittest
from DeepSeekRP.tests.v4 import test_p3 as fixtures
from DeepSeekRP.personaweaver.storage import Conflict


class MemoryV402Tests(unittest.TestCase):
    setUp = fixtures.JobTests.setUp
    bind = fixtures.JobTests.bind
    tool = fixtures.JobTests.tool


def event(self):
    self.bind()
    args={'action':'create','value':{'summary':'猫咪喂养记录','period_start':'2026-01-01','period_end':'2026-01-02','participants':['p'],'keywords':['猫咪']}}
    first=self.tool('apply_event_memory',args,'create')
    self.assertEqual(first,self.tool('apply_event_memory',args,'create'))
    self.assertTrue(first['id'].startswith('evt_'))
    self.assertEqual(len(self.app.memory.list(self.key,'event')),1)
    with self.assertRaises(Conflict) as caught:self.tool('apply_event_memory',{**args,'value':{**args['value'],'summary':'changed'}},'create')
    failures=[caught.exception.failure_id]
    for action in ('apply','merge','delete','revoke'):
        with self.assertRaises(ValueError) as caught:self.tool('apply_event_memory',{**args,'action':action},action)
        failures.append(caught.exception.failure_id)
    with self.assertRaises(Conflict):self.tool('complete_memory_stage',{'outcome':'no_change'},'finish')
    self.tool('apply_event_memory',args,'create')
    with self.assertRaisesRegex(Conflict,'unresolved_write_failure'):self.tool('complete_memory_stage',{'outcome':'committed'},'finish')
    self.tool('apply_event_memory',dict(args,corrects_failures=failures),'explicit-correction')
    self.assertEqual(self.tool('complete_memory_stage',{'outcome':'committed'},'finish')['commits'],2)


def knowledge(self):
    self.bind('knowledge')
    args={'action':'create','value':{'text':'猫咪术语','category':'term_definition','basis':'definition','keywords':['猫咪']}}
    first=self.tool('apply_knowledge_memory',args,'create')
    self.assertEqual(first,self.tool('apply_knowledge_memory',args,'create'))
    ident=first['id']
    self.assertEqual(self.tool('read_memory',{'query':'猫咪'})['memories'][0]['id'],ident)
    with self.app.db.transaction(read_only=True) as c:self.assertEqual(c.execute('SELECT count(*) FROM extraction_reads').fetchone()[0],0)
    revoke={'action':'revoke','entry_id':ident,'expected_revision':1}
    with self.assertRaises(Conflict):self.tool('apply_knowledge_memory',revoke,'revoke')
    detail=self.tool('read_memory',{'kind':'knowledge','id':ident})
    self.assertEqual(detail['revision'],1)
    self.tool('apply_knowledge_memory',args,'second')
    with self.assertRaises(Conflict):self.tool('apply_knowledge_memory',revoke,'revoke')
    detail=self.tool('read_memory',{'kind':'knowledge','id':ident});revoke['expected_revision']=detail['revision']
    result=self.tool('apply_knowledge_memory',revoke,'revoke')
    self.assertEqual(result,self.tool('apply_knowledge_memory',revoke,'revoke'))
    remaining=self.tool('read_memory',{'query':'猫咪','kind':'knowledge'})['memories']
    self.assertEqual(len(remaining),1);self.assertNotEqual(remaining[0]['id'],ident)
    old=self.app.memory.read(self.key,'knowledge','scope')['entries']
    self.assertEqual(len(old),2);self.assertEqual({e['text'] for e in old},{'猫咪术语'})
    with self.assertRaises(ValueError):self.tool('read_memory',{'query':'猫咪','kind':'profile'})
    self.assertEqual(self.tool('complete_memory_stage',{'outcome':'committed'},'finish')['commits'],3)


def capacity(self):
    self.bind('person');self.tool('read_memory',{'kind':'profile','id':'p'})
    entries=[{'entry_id':str(i),'text':'喂养事实'+str(i),'category':'identity','basis':'self_report'} for i in range(100)]
    args={'id':'p','expected_revision':0,'value':{'entries':entries}}
    self.tool('apply_profile_memory',args,'100')
    self.tool('read_memory',{'kind':'profile','id':'p'})
    with self.assertRaises(ValueError):self.tool('apply_profile_memory',{**args,'expected_revision':1,'value':{'entries':entries+[dict(entries[0],entry_id='101')]}},'101')
    updated=[dict(e) for e in entries];updated[-1]['text']='宠物名字合成小白'
    self.tool('apply_profile_memory',{**args,'expected_revision':1,'value':{'entries':updated}},'fixed')
    stored=self.app.memory.read(self.key,'profile','p')['entries']
    self.assertEqual(len(stored),100);self.assertIn('喂养事实0',[e['text'] for e in stored])

MemoryV402Tests.test_event_create=event
MemoryV402Tests.test_knowledge_create_revoke=knowledge
MemoryV402Tests.test_profile_capacity=capacity

class CardsTests(unittest.TestCase):
    def test_boundaries_random_mapping_idempotency_and_scope(self):
        import tempfile,random
        from pathlib import Path
        from DeepSeekRP.personaweaver.storage import Database
        from DeepSeekRP.personaweaver.cards import draw,DEFAULT_CATALOG
        DECK=DEFAULT_CATALOG['decks'][0]
        with tempfile.TemporaryDirectory() as root:
            db=Database(Path(root)/'memory.sqlite')
            for n in (1,22):
                args=dict(deck_name='tarot',count=n)
                result=draw(db,'main',args,str(n),random.Random(17))
                self.assertEqual(len(result['cards']),n)
                self.assertEqual(len({c['card_id'] for c in result['cards']}),n)
                self.assertEqual(result,draw(db,'main',args,str(n),random.Random(42)))
                for card in result['cards']:
                    source=next(c for c in DECK['cards'] if c['card_id']==card['card_id'])
                    self.assertEqual(card['meaning'],source['orientations']['upright' if card['orientation']=='正位' else 'reversed'])
            for n in (0,23,True,1.5):
                with self.assertRaises(ValueError):draw(db,'main',dict(deck_name='tarot',count=n),'bad')
            with self.assertRaises(ValueError):draw(db,'main',dict(deck_name='unknown',count=1),'bad')
            with self.assertRaises(Conflict):draw(db,'other',dict(deck_name='tarot',count=1),'1')

class SearchTests(unittest.TestCase):
    setUp=fixtures.JobTests.setUp
    def test_kind_filter_before_limit_pagination_scope_and_no_loads(self):
        from DeepSeekRP.personaweaver.recall import retrieve
        for i in range(10):self.app.memory.apply(self.key,'event',f'e{i}',0,dict(summary='共同关键词',period_start='2026-01-01',period_end='2026-01-01',keywords=['共同关键词']),'e'+str(i))
        self.app.memory.apply(self.key,'knowledge','scope',0,{'entries':[dict(entry_id='k'+str(i),text='共同关键词',category='term_definition',basis='definition') for i in range(3)]},'k')
        first=self.app.tool(self.session,'read_memory',dict(query='共同关键词',kind='knowledge',limit=2),'s1')
        second=self.app.tool(self.session,'read_memory',dict(query='共同关键词',kind='knowledge',limit=2,offset=first['next_offset']),'s2')
        self.assertEqual([x['id'] for x in first['memories']+second['memories']],['k0','k1','k2'])
        self.assertTrue(first['has_more']);self.assertFalse(second['has_more'])
        with self.app.db.transaction() as c:
            self.assertEqual([d['id'] for d in retrieve(c,self.key,'共同关键词',3,kind='knowledge')],['k0','k1','k2'])
            self.assertEqual(retrieve(c,('foreign','group','g'),'共同关键词'),[])
            self.assertEqual(c.execute('SELECT count(*) FROM recall_loads').fetchone()[0],0)
        other=self.app.control.configure_scope('foreign','group','g','test',True)
        self.app.memory.apply(('foreign','group','g'),'event','foreign-event',0,dict(summary='共同关键词',period_start='2026-01-01',period_end='2026-01-01',keywords=['共同关键词']),'foreign')
        isolated=self.app.tool(other['session_id'],'read_memory',dict(query='共同关键词'),'foreign-search')
        self.assertEqual([r['id'] for r in isolated['memories']],['foreign-event'])
        own=self.app.tool(self.session,'read_memory',dict(query='共同关键词',limit=50),'own-search')
        self.assertNotIn('foreign-event',[r['id'] for r in own['memories']])
        self.assertEqual(self.app.tool(self.session,'read_memory',dict(query='绝对不匹配'), 'empty')['memories'],[])
        for args in ({'query':' '},{'query':'x','id':'k0'},{'query':'x','kind':'profile'},{'query':'x','limit':True}):
            with self.assertRaises(ValueError):self.app.tool(self.session,'read_memory',args,'invalid')

class PressureTests(unittest.TestCase):
    setUp=fixtures.JobTests.setUp

    def test_only_new_multimage_soft_pressure_is_deferred(self):
        from unittest.mock import patch
        from DeepSeekRP.personaweaver.budgets import target,reserve
        cfg=self.app.config.get();soft=target(cfg)*cfg['rotation']['soft_percent']/100
        metrics=dict(measurement={'totalTokens':soft-reserve(cfg)-1000},media={'count':0,'bytes':0},estimated_request_bytes=65536)
        incoming=dict(text='',segments=[dict(type='image',inline='AAAA') for _ in range(4)])
        with patch.object(self.app.rotations,'trigger') as trigger:
            self.assertIsNone(self.app.rotations.pressure(self.row,metrics,incoming));trigger.assert_not_called()
            self.app.rotations.pressure(self.row,metrics);trigger.assert_not_called()
            self.app.rotations.pressure(self.row,{**metrics,'measurement':{'totalTokens':soft-reserve(cfg)+1}},incoming)
            trigger.assert_called_once_with(self.session)
        with patch.object(self.app.rotations,'trigger') as trigger:
            self.app.rotations.pressure(self.row,metrics,{**incoming,'segments':incoming['segments'][:3]})
            trigger.assert_called_once_with(self.session)
        with patch.object(self.app.rotations,'trigger'):
            self.assertIsNotNone(self.app.rotations.pressure(self.row,{**metrics,'media':{'count':24,'bytes':0}},incoming))
