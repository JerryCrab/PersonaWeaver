import os
import json
import unittest
import urllib.request
import urllib.error
from DeepSeekRP.agent_runtime.tests.support.p0.service import DomainService, DomainServer
from DeepSeekRP.agent_runtime.tests.support.p0.bridge import HostBridge, OneBotReplies, onebot_message, scope


class Contracts(unittest.TestCase):
    def test_python_authority_cas_and_idempotency(self):
        s = DomainService()
        self.addCleanup(s.db.close)
        s.bind('main', 'qq:1:group:2')
        s.bind('child', 'qq:1:group:2', 'extract', 'knowledge')
        def call(session, method, args, op):
            return s.call(dict(version=1, session=session, method=method, args=args, operation_id=op))
        with self.assertRaises(PermissionError):
            call('child', 'send_group_message', {'text': 'bad'}, 'x')
        with self.assertRaises(PermissionError):
            call('main', 'apply_memory', {'kind': 'knowledge'}, 'y')
        args = {'kind': 'knowledge', 'expected_revision': 0, 'text': 'synthetic'}
        self.assertEqual(call('child', 'apply_memory', args, 'a')['revision'], 1)
        self.assertEqual(call('child', 'apply_memory', args, 'a')['revision'], 1)
        with self.assertRaises(ValueError):
            call('child', 'apply_memory', args, 'b')
        result = call('main', 'send_group_message', {'text': 'ok'}, 'send')
        self.assertEqual(call('main', 'send_group_message', {'text': 'ok'}, 'send'), result)
        self.assertEqual(len(s.sent), 1)
        with self.assertRaises(ValueError):
            call('main', 'send_group_message', {'text': 'different'}, 'send')
        s.generations['qq:1:group:2'] = 2
        with self.assertRaises(PermissionError):
            call('main', 'send_group_message', {'text': 'ok'}, 'send2')

    def test_http_auth_and_version(self):
        service = DomainService(); self.addCleanup(service.db.close)
        service.bind('main', 'qq:1:group:2')
        with DomainServer(service, 'synthetic-token') as server:
            raw = json.dumps(dict(version=1, session='main', method='read_memory', args={}, operation_id='r')).encode()
            req = urllib.request.Request(server.url, raw, {'Authorization': 'Bearer synthetic-token'})
            with urllib.request.urlopen(req) as response:
                self.assertTrue(json.load(response)['ok'])
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(urllib.request.Request(server.url, raw))
            wrong = json.loads(raw); wrong.update(version=999, method='send_group_message', args={'text':'must not send'}, operation_id='bad-version')
            req = urllib.request.Request(server.url, json.dumps(wrong).encode(), {'Authorization':'Bearer synthetic-token'})
            with urllib.request.urlopen(req) as response:
                self.assertEqual(json.load(response), {'ok':False, 'error':'ValueError'})
            self.assertEqual(service.sent, [])
            self.assertIsNone(service.db.execute('SELECT 1 FROM operations WHERE id=?', ('bad-version',)).fetchone())

    def test_host_lifetime_receipts_and_dedup(self):
        sent = []
        bridge = HostBridge({'1': lambda group, text: sent.append((group, text))})
        generation = bridge.handshake(1, True)['generation']
        result = bridge.send('d1', '1', '2', 'hello', generation)
        self.assertTrue(result['host_accepted']); self.assertEqual(result['status'], 'unknown')
        bridge.send('d1', '1', '2', 'hello', generation)
        self.assertEqual(len(sent), 1)
        bridge.handshake(1, True)
        with self.assertRaises(PermissionError):
            bridge.send('d2', '1', '2', 'late', generation)
        event = onebot_message(dict(post_type='message', message_type='group', self_id=1, group_id=2, user_id=3, message_id=4, time=10,
            message=[{'type':'text','data':{'text':'hello'}},{'type':'at','data':{'qq':'1'}},{'type':'reply','data':{'id':'0'}},{'type':'image','data':{'file':'remote-only'}}]))
        self.assertEqual(event['scope'], scope('1', '2'))
        self.assertFalse(bridge.accept(event)['block'])
        self.assertTrue(bridge.accept(event)['duplicate'])
        self.assertEqual([x['type'] for x in event['segments']], ['text', 'at', 'reply', 'image'])
        event['message'] = []
        self.assertIsNone(onebot_message(dict(post_type='message', message_type='group', self_id=1, user_id=1)))

    def test_napcat_out_of_order_api(self):
        replies = OneBotReplies()
        replies.request('a', 2, 'one'); replies.request('b', 2, 'two')
        self.assertEqual(replies.response({'echo':'b','status':'ok','retcode':0,'data':{'message_id':9}})['status'], 'confirmed')
        self.assertEqual(replies.response({'echo':'a','status':'failed','retcode':100})['status'], 'failed')
        replies.request('c', 2, 'three')
        self.assertEqual(replies.pending['c']['status'], 'unknown')


class ManagedRuntime(unittest.TestCase):
    def test_python_managed_dsh_and_authenticated_domain_ipc(self):
        import tempfile
        from DeepSeekRP.agent_runtime.tests.support.p0.manager import RuntimeManager
        node = os.environ.get('PW_TEST_NODE', 'node')
        service = DomainService(); self.addCleanup(service.db.close)
        service.bind('managed-main', 'qq:1:group:2')
        service.bind('managed-child', 'qq:1:group:2', 'extract', 'knowledge', 'forbid')
        with tempfile.TemporaryDirectory() as root, DomainServer(service, 'synthetic-secret') as server:
            manager = RuntimeManager(node, server.url, 'synthetic-secret', root)
            try:
                manager.request('create', session='managed-main', binding={'role':'main','policy':'auto'})
                result = manager.request('prompt', session='managed-main', data={'message_id':'m1','text':'hello without mention'})
                self.assertEqual(result['status'], 'idle')
                self.assertEqual(len(service.sent), 1)
                self.assertEqual(service.sent[0]['text'], 'synthetic managed delivery')
                manager.request('fork', parent='managed-main', session='managed-child', binding={'role':'extract','phase':'knowledge','policy':'forbid'})
                result = manager.request('prompt', session='managed-child', kind='control', data={'phase':'knowledge'})
                self.assertIn('hello without mention', json.dumps(result['history']))
                self.assertEqual(len(service.sent), 1)
            finally:
                manager.close()
            self.assertEqual(manager.process.returncode, 0)

class RecoveryContracts(unittest.TestCase):
    def test_persisted_operation_replay_and_scope_isolation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'control.sqlite')
            request = dict(version=1, session='main', method='send_group_message', args={'text':'one'}, operation_id='stable-operation')
            old = DomainService(path); old.bind('main', 'qq:1:group:2')
            receipt = old.call(request); old.db.close()
            restored = DomainService(path)
            self.addCleanup(restored.db.close)
            with self.assertRaises(PermissionError):
                restored.call(request)  # 恢复后先重绑，不能从模型参数恢复权限。
            restored.bind('main', 'qq:1:group:2')
            self.assertEqual(restored.call(request), receipt)
            self.assertEqual(restored.sent, [])
            restored.bind('other', 'qq:9:group:2')
            restored.memory['qq:1:group:2'] = [{'text':'private scope fixture'}]
            other = restored.call(dict(version=1, session='other', method='read_memory', args={}, operation_id='other-read'))
            self.assertEqual(other, {'memories':[]})
            for invalid in ([], dict(request, version=2), dict(request, args=[])):
                with self.assertRaises(ValueError):
                    restored.call(invalid)

    def test_host_send_exception_is_unknown_without_retry_and_bots_are_separate(self):
        counts = {'a':0,'b':0}
        def a(group, text):
            counts['a'] += 1
            raise OSError('synthetic post-send failure')
        def b(group, text):
            counts['b'] += 1
        bridge = HostBridge({'a':a, 'b':b})
        with self.assertRaises(PermissionError): bridge.handshake(2, True)
        with self.assertRaises(PermissionError): bridge.handshake(1, False)
        generation = bridge.handshake(1, True)['generation']
        with self.assertRaises(OSError): bridge.send('a1','a','g','one',generation)
        self.assertEqual(bridge.send('a1','a','g','one',generation)['status'],'unknown')
        bridge.send('b1','b','g','two',generation)
        self.assertEqual(counts, {'a':1,'b':1})
        with self.assertRaises(ValueError): bridge.send('a1','b','g','one',generation)


class OneBotSocketContract(unittest.IsolatedAsyncioTestCase):
    async def test_forward_ws_events_reverse_order_replies_and_disconnect_unknown(self):
        from websockets.asyncio.server import serve
        from websockets.asyncio.client import connect
        received = []
        async def mock_napcat(ws):
            await ws.send(json.dumps(dict(post_type='message',message_type='group',self_id=1,user_id=3,group_id=2,message_id=4,time=10,message=[{'type':'text','data':{'text':'synthetic'}}])))
            for _ in range(2): received.append(json.loads(await ws.recv()))
            for item in reversed(received):
                await ws.send(json.dumps({'echo':item['echo'],'status':'ok','retcode':0,'data':{'message_id':item['echo']+'-platform'}}))
            received.append(json.loads(await ws.recv()))
            await ws.close()  # 发送后断开，没有确认，不生成重试。
        async with serve(mock_napcat,'127.0.0.1',0) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect(f'ws://127.0.0.1:{port}') as ws:
                event = onebot_message(json.loads(await ws.recv()))
                self.assertEqual(event['scope'],'qq:1:group:2')
                host = HostBridge({})
                self.assertFalse(host.accept(event)['duplicate'])
                self.assertTrue(host.accept(event)['duplicate'])
                replies = OneBotReplies()
                for echo in ('a','b'):
                    await ws.send(json.dumps(replies.request(echo,2,echo)))
                for _ in range(2): replies.response(json.loads(await ws.recv()))
                self.assertEqual(replies.pending['a']['message_id'],'a-platform')
                self.assertEqual(replies.pending['b']['message_id'],'b-platform')
                await ws.send(json.dumps(replies.request('c',2,'last')))
                await ws.wait_closed()
                self.assertEqual(replies.pending['c']['status'],'unknown')
        self.assertEqual([r['echo'] for r in received],['a','b','c'])
        replies.request('d',2,'malformed successful response')
        self.assertEqual(replies.response({'echo':'d','status':'ok','retcode':0,'data':None})['status'],'unknown')

if __name__ == '__main__':
    unittest.main()
