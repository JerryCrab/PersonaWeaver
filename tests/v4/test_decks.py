"""Static deck catalog: temporary roots, no model/platform, no user state."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from DeepSeekRP.personaweaver.cards import load_decks, validate_catalog, draw, DEFAULT_CATALOG, MAX_BYTES
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.personaweaver.storage import Conflict


def ordinary(n=30):
    return dict(schema_version=1,decks=[dict(deck_id='daily',name='每日灵感',aliases=['灵感'],cards=[dict(card_id='c'+str(i),name='卡'+str(i),text='观察提示'+str(i)) for i in range(n)])])


class DeckTests(unittest.TestCase):
    def test_plain_deck_restart_override_and_old_operation(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'decks.json';path.write_text(json.dumps(ordinary(),ensure_ascii=False))
            original=path.read_bytes();app=Application(root)
            try:
                scope=app.control.configure_scope('bot','group','g','test',True);session=scope['session_id']
                args=dict(deck_name='灵感',count=30)
                first=app.tool(session,'draw_cards',args,'op')
                self.assertEqual(len({c['card_id'] for c in first['cards']}),30)
                self.assertTrue(all('text' in c and 'orientation' not in c and 'meaning' not in c for c in first['cards']))
                with self.assertRaisesRegex(ValueError,'unknown_deck'):app.tool(session,'draw_cards',dict(deck_name='tarot',count=1),'no-default')
                # Direct file editing cannot hot-reload an already-running instance.
                changed=ordinary(1);changed['decks'][0].update(deck_id='other',name='其他',aliases=[])
                path.write_text(json.dumps(changed));self.assertEqual(len(app.tool(session,'draw_cards',args,'still-old')['cards']),30)
            finally:app.close()
            modified=path.read_bytes();self.assertNotEqual(original,modified)
            app=Application(root)
            try:
                self.assertEqual(app.tool(session,'draw_cards',args,'op'),first)
                with self.assertRaisesRegex(ValueError,'unknown_deck'):app.tool(session,'draw_cards',args,'new-op')
                with self.assertRaisesRegex(ValueError,'card_count_out_of_range'):app.tool(session,'draw_cards',dict(deck_name='other',count=2),'too-many')
                with self.assertRaises(Conflict):app.tool(session,'draw_cards',dict(deck_name='other',count=1),'op')
                self.assertEqual(app.tool(session,'draw_cards',dict(deck_name='other',count=1),'other')['deck_id'],'other')
                self.assertEqual(path.read_bytes(),modified)
            finally:app.close()

    def test_default_multi_deck_and_optional_orientation(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(len(load_decks(root)['decks'][0]['cards']),22)
            self.assertFalse((Path(root)/'decks.json').exists())
            catalog=copy.deepcopy(DEFAULT_CATALOG);catalog['decks']+=ordinary(2)['decks'];validate_catalog(catalog)
            app=Application(root)
            try:
                for bit,expected in [(0,'逆位'),(1,'正位')]:
                    from random import Random
                    class FixedOrientation:
                        sample=Random(7).sample
                        def getrandbits(self, n):return bit
                    result=draw(app.db,'session',dict(deck_name='tarot',count=22),'orient'+str(bit),FixedOrientation(),catalog=catalog)
                    self.assertTrue(all(c['orientation']==expected for c in result['cards']))
                result=draw(app.db,'session',dict(deck_name='daily',count=2),'plain',catalog=catalog)
                self.assertEqual(len(result['cards']),2)
                for count in (0,-1,True,1.5):
                    with self.assertRaisesRegex(ValueError,'invalid_card_parameters'):draw(app.db,'session',dict(deck_name='daily',count=count),'bad',catalog=catalog)
            finally:app.close()

    def test_validation_rejects_malformed_and_ambiguous_catalogs(self):
        cases=[]
        def case(code,edit):
            value=ordinary(2);edit(value);cases.append((code,value))
        case('deck_config_text',lambda d:d['decks'][0].update(description=' '))
        case('deck_config_text',lambda d:d['decks'][0].update(description='x'*1001))
        case('deck_config_version',lambda d:d.update(schema_version=2))
        case('deck_config_version',lambda d:d.update(schema_version=True))
        case('deck_config_decks',lambda d:d.update(decks=[]))
        case('deck_config_empty_deck',lambda d:d['decks'][0].update(cards=[]))
        case('deck_config_duplicate_deck_id',lambda d:d['decks'].append(copy.deepcopy(d['decks'][0])))
        case('deck_config_ambiguous_name',lambda d:d['decks'].append({**copy.deepcopy(d['decks'][0]),'deck_id':'another'}))
        case('deck_config_duplicate_card_id',lambda d:d['decks'][0]['cards'].append(copy.deepcopy(d['decks'][0]['cards'][0])))
        case('deck_config_missing_content',lambda d:d['decks'][0]['cards'][0].pop('text'))
        case('deck_config_fields',lambda d:d['decks'][0]['cards'][0].update(orientations={'upright':'仅正位'}))
        case('deck_config_fields',lambda d:d['decks'][0].update(script='forbidden'))
        case('deck_config_id',lambda d:d['decks'][0].update(deck_id='../path'))
        case('deck_config_text',lambda d:d['decks'][0]['cards'][0].update(text=' '))
        for error,value in cases:
            with self.subTest(error=error),self.assertRaisesRegex(ValueError,error):validate_catalog(value)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'decks.json'
            for raw,error in [(b'{','deck_config_json'),(b'{"schema_version":1,"schema_version":1,"decks":[]}', 'deck_config_duplicate_json_key'),(b'\xff','deck_config_json'),(b' '* (MAX_BYTES+1),'deck_config_too_large')]:
                path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError,error):Application(root)
            path.unlink();path.symlink_to(Path(root)/'missing.json')
            with self.assertRaisesRegex(ValueError,'deck_config_symlink'):load_decks(root)

    def test_model_visible_card_errors(self):
        from DeepSeekRP.personaweaver.domain import DomainServer
        import urllib.request, urllib.error
        with tempfile.TemporaryDirectory() as root:
            app=Application(root);scope=app.control.configure_scope('bot','group','g','test',True)
            server=DomainServer(app.tool,'synthetic')
            try:
                for name,count,code in [('missing',1,'unknown_deck'),('tarot',23,'card_count_out_of_range')]:
                    body=dict(version=1,session=scope['session_id'],method='draw_cards',args=dict(deck_name=name,count=count),operation_id=code)
                    req=urllib.request.Request(server.url,data=json.dumps(body).encode(),headers={'Authorization':'Bearer synthetic','Content-Type':'application/json'})
                    with self.assertRaises(urllib.error.HTTPError) as caught:urllib.request.urlopen(req)
                    with caught.exception as response:
                        result=json.load(response);self.assertEqual(result['error'],code);self.assertTrue(result['detail']['next_step'])
            finally:server.close();app.close()
