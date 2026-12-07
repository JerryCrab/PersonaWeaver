import asyncio
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import websockets
from DeepSeekRP.personaweaver.runtime import Application
from DeepSeekRP.adapters.napcat.client import NapCatClient, normalize
from DeepSeekRP.personaweaver.host import HostServer

NODE=os.environ.get('PW_TEST_NODE', 'node')


class Provider(BaseHTTPRequestHandler):
    calls=[]
    def log_message(self,*args):pass
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append(body)
        if getattr(self.server,'fail_requests',False):
            self.send_response(500);self.end_headers();self.wfile.write(b'injected provider failure');return
        # 每个新 group 输入提出一次发送；工具结果后只输出内部文本。
        outputs=[x for x in body['input'] if x.get('type')=='function_call_output']
        groups=[x for x in body['input'] if x.get('role')=='user']
        if not getattr(self.server,'only_internal',False) and len(outputs)<len(groups):
            item={'type':'function_call','id':'fc_'+str(len(self.server.calls)),'call_id':'call_'+str(len(self.server.calls)),
                  'name':'send_group_message','arguments':json.dumps(getattr(self.server,'send_arguments',{'text':'synthetic delivery','responding_to_ids':['m1']}))}
        else:
            item={'type':'message','id':'msg_'+str(len(self.server.calls)),'role':'assistant','content':[{'type':'output_text','text':getattr(self.server,'response_text','internal text'),'annotations':[]}]}
        events=[{'type':'response.created','response':{'id':'r'}},
                {'type':'response.output_item.added','output_index':0,'item':item},
                {'type':'response.output_item.done','output_index':0,'item':item},
                {'type':'response.completed','response':{'id':'r','status':'completed','output':[item],'usage':{'input_tokens':10,'output_tokens':2,'total_tokens':12}}}]
        if getattr(self.server,'response_text',None) is not None and item['type']=='message':
            # 显式流式fixture；正文由真实delta交付，最终item保留相同原文。
            events[1]['item']={**item,'content':[]}
            events[2:2]=[{'type':'response.content_part.added','output_index':0,'content_index':0,'part':{'type':'output_text','text':'','annotations':[]}},
                         {'type':'response.output_text.delta','output_index':0,'content_index':0,'delta':self.server.response_text}]
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
        self.wfile.write(''.join('data: '+json.dumps(e)+'\n\n' for e in events).encode())


class RuntimeTests(unittest.TestCase):
    def test_real_dsh_local_provider_platform_and_recovery(self):
        with tempfile.TemporaryDirectory() as root:
            provider=ThreadingHTTPServer(('127.0.0.1',0),Provider);provider.calls=[]
            thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start()
            os.environ['PW_TEST_KEY']='synthetic'
            app=Application(root,NODE)
            sends=[]
            async def onebot(ws):
                async for raw in ws:
                    data=json.loads(raw);sends.append(data)
                    await ws.send(json.dumps({'echo':data['echo'],'status':'ok','retcode':0,'data':{'message_id':'sent-'+str(len(sends))}}))
            async def listen():return await websockets.serve(onebot,'127.0.0.1',0)
            server=asyncio.run_coroutine_threadsafe(listen(),app.loop).result()
            port=server.sockets[0].getsockname()[1]
            cfg=app.config.snapshot();cfg['value']['enabled']=True
            cfg['value']['model'].update(base_url=f'http://127.0.0.1:{provider.server_port}/v1',api_key_env='PW_TEST_KEY',id='synthetic')
            cfg['value']['napcat'].update(enabled=True,url=f'ws://127.0.0.1:{port}',bot_id='bot')
            app.config.update(cfg['value'],cfg['revision'])
            scope=app.control.configure_scope('bot','group','g','napcat',True)
            app.apply_connections()
            deadline=time.monotonic()+10
            while not app.napcat.stats['online'] and time.monotonic()<deadline:time.sleep(.05)
            message=dict(bot_id='bot',scope_type='group',scope_id='g',sender_id='person',message_id='m1',segments=[{'type':'text','data':{'text':'/compact .ai stop ordinary text'}}],text='/compact .ai stop ordinary text',mentions=['bot'])
            try:
                app.accept(message,'napcat');app.accept(message,'napcat')
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    status=app.control.status()
                    if status['inputs'] and status['inputs'][0]['status']!='queued' and status['inputs'][0]['status']!='running':break
                    time.sleep(.1)
                self.assertEqual(status['inputs'][0]['status'],'complete',status)
                self.assertEqual(len(sends),1,status)
                self.assertEqual(status['obligations'][0]['status'],'confirmed')
                from DeepSeekRP.personaweaver.diagnostics import view
                diagnostic=view(app,dict(bot_id='bot',scope_type='group',scope_id='g'))['items'][0]
                self.assertEqual(diagnostic['deliveries'][0]['status'],'confirmed')
                self.assertTrue(any(e.get('type')=='tool/result' and e.get('call_id') for e in diagnostic['events']))
                self.assertNotIn('/compact .ai stop ordinary text',json.dumps(diagnostic))
                self.assertNotIn('synthetic delivery',json.dumps(diagnostic))
                self.assertNotIn('internal text',json.dumps(diagnostic))
                self.assertTrue(provider.calls)
                system=[x for x in provider.calls[0]['input'] if x.get('role') in ('system','developer')]
                self.assertEqual(len(system),1)
                self.assertEqual(system,[{'role':'system','content':app.personas.freeze(scope['session_id'],'bot')['rendered']}])
                self.assertNotIn('mock revision',json.dumps(provider.calls))
                session=scope['session_id']
                app.dsh.close();app.opened.clear()
                # 真正恢复同一 session，而不是另建新身份。
                dsh=app._ensure_dsh();dsh.request('open',session=session,resume=True)
                history=dsh.request('history',session=session)['messages']
                self.assertIn('internal text',json.dumps(history));self.assertEqual(len(sends),1)
                app.opened.add(session)
                app.control.configure_scope('bot','group','g','napcat',True,True)
                app.accept({**message,'message_id':'m2'},'napcat')
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    status=app.control.status()
                    if status['inputs'][0]['status'] in ('complete','uncertain','failed'):break
                    time.sleep(.1)
                self.assertEqual(len(sends),1)
                app.control.configure_scope('bot','group','g','napcat',True,False)
                provider.only_internal=True
                app.accept({**message,'message_id':'m3'},'napcat')
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    status=app.control.status()
                    if status['inputs'][0]['status'] in ('complete','uncertain','failed'):break
                    time.sleep(.1)
                unmet=next(x for x in status['obligations'] if x['message_id']=='m3')
                self.assertEqual((unmet['status'],unmet['reminders']),('unsatisfied',1))
                self.assertEqual(len(sends),1)
                # Every wire request, including tool continuation and resumed turns, has exactly the approved prefix.
                for request in provider.calls:
                    prompts=[x for x in request['input'] if x.get('role') in ('system','developer')]
                    self.assertEqual(prompts,[{'role':'system','content':app.personas.freeze(scope['session_id'],'bot')['rendered']}])
                followups=[request for request in provider.calls if any(x.get('type')=='function_call_output' for x in request['input'])]
                self.assertTrue(followups)
                for request in followups:
                    calls={x['call_id'] for x in request['input'] if x.get('type')=='function_call'}
                    self.assertTrue(all(x['call_id'] in calls for x in request['input'] if x.get('type')=='function_call_output'))
            finally:
                async def stop():server.close();await server.wait_closed()
                asyncio.run_coroutine_threadsafe(stop(),app.loop).result()
                app.close();provider.shutdown();provider.server_close();thread.join();os.environ.pop('PW_TEST_KEY',None)

    def test_single_writer_and_isolated_admin(self):
        from DeepSeekRP.personaweaver.admin import AdminService
        with tempfile.TemporaryDirectory() as root:
            app=Application(root,NODE)
            try:
                with self.assertRaises(RuntimeError):Application(root,NODE)
                admin=AdminService(app)
                self.assertEqual(admin.test({'username':'test'},{})['simulated_sends'],1)
                self.assertEqual(admin.test({'username':'test'},{'silent':True})['simulated_sends'],0)
                self.assertEqual(app.control.status()['deliveries'],[])
            finally:app.close()


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_echo_reorder_and_disconnect(self):
        requests=[];connections=[]
        async def handler(ws):
            connections.append(ws)
            if len(connections)>1:
                await ws.wait_closed();return
            a=json.loads(await ws.recv());b=json.loads(await ws.recv());requests.extend([a,b])
            for value in (b,a):
                await ws.send(json.dumps({'echo':value['echo'],'status':'ok','retcode':0,'data':{'message_id':value['params']['message'][0]['data']['text']}}))
            await ws.recv();await ws.close()
        server=await websockets.serve(handler,'127.0.0.1',0)
        client=NapCatClient({'url':f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}','bot_id':'b'},'',lambda *a:None)
        task=asyncio.create_task(client.run())
        try:
            for _ in range(100):
                if client.socket:break
                await asyncio.sleep(.01)
            scope=dict(bot_id='b',scope_type='group',scope_id='g')
            a,b=await asyncio.gather(client.send(scope,{'text':'A'},'a'),client.send(scope,{'text':'B'},'b'))
            self.assertEqual((a['message_id'],b['message_id']),('A','B'))
            self.assertEqual((await client.send(scope,{'text':'C'},'c'))['status'],'unknown')
            for _ in range(100):
                if len(connections)>1:break
                await asyncio.sleep(.01)
            self.assertGreaterEqual(len(connections),2)
        finally:
            await client.close();await task;server.close();await server.wait_closed()

    async def test_bridge_generation_and_unknown(self):
        host=HostServer(0,'synthetic',lambda message,adapter:{'status':'queued'})
        await host.start()
        url=f'ws://127.0.0.1:{host.port}'
        async with websockets.connect(url) as first:
            await first.send(json.dumps({'version':1,'token':'wrong','bot_id':'b'}))
            with self.assertRaises(websockets.exceptions.ConnectionClosed):await first.recv()
        async with websockets.connect(url) as first:
            await first.send(json.dumps({'version':1,'token':'synthetic','bot_id':'b'}));old=json.loads(await first.recv())
            async with websockets.connect(url) as second:
                await second.send(json.dumps({'version':1,'token':'synthetic','bot_id':'b'}));new=json.loads(await second.recv())
                self.assertNotEqual(old['generation'],new['generation'])
                with self.assertRaises(websockets.exceptions.ConnectionClosed):await first.recv()
                task=asyncio.create_task(host.send(dict(bot_id='b',scope_type='group',scope_id='g'),{'text':'x'},'op'))
                send=json.loads(await second.recv())
                await second.send(json.dumps({'type':'receipt','generation':new['generation'],'id':send['id'],'host_accepted':True,'status':'confirmed'}))
                self.assertEqual((await task)['status'],'unknown')
        await host.close()

    async def test_bridge_receipt_can_arrive_during_input_acceptance(self):
        loop=asyncio.get_running_loop()
        def accept(message,adapter):
            return asyncio.run_coroutine_threadsafe(host.send(dict(bot_id='b',scope_type='group',scope_id='g'),{'text':'privacy'},'privacy-op'),loop).result(2)
        host=HostServer(0,'synthetic',accept);await host.start()
        try:
            async with websockets.connect(f'ws://127.0.0.1:{host.port}') as ws:
                await ws.send(json.dumps({'version':1,'token':'synthetic','bot_id':'b'}));hello=json.loads(await ws.recv())
                await ws.send(json.dumps({'type':'input','generation':hello['generation'],'id':'m','message':{'bot_id':'b'}}))
                request=json.loads(await asyncio.wait_for(ws.recv(),2));self.assertEqual(request['type'],'send')
                await ws.send(json.dumps({'type':'receipt','generation':hello['generation'],'id':request['id'],'host_accepted':True}))
                ack=json.loads(await asyncio.wait_for(ws.recv(),2))
                self.assertEqual(ack['result']['status'],'unknown');self.assertTrue(ack['result']['host_accepted'])
        finally:await host.close()

    async def test_actual_thin_client_lifecycle(self):
        from DeepSeekRP.adapters.olivos.thin import ThinBridge
        received=[];sent=[]
        host=HostServer(0,'synthetic',lambda message,adapter:received.append(message) or {'accepted':True});await host.start()
        with tempfile.TemporaryDirectory() as root:
            client=ThinBridge('b',lambda *args:sent.append(args),f'ws://127.0.0.1:{host.port}','synthetic',root+'/ledger')
            try:
                client.enqueue({'bot_id':'b','message_id':'m','scope_type':'group','scope_id':'g','segments':[]})
                for _ in range(200):
                    if received:break
                    await asyncio.sleep(.01)
                self.assertEqual(len(received),1)
                result=await host.send(dict(bot_id='b',scope_type='group',scope_id='g'),{'text':'synthetic'},'d')
                self.assertEqual(result['status'],'unknown');self.assertEqual(len(sent),1)
                await host.send(dict(bot_id='b',scope_type='group',scope_id='g'),{'text':'synthetic'},'d')
                self.assertEqual(len(sent),1)
            finally:await asyncio.to_thread(client.close)
        await host.close()

    def test_segments_identity(self):
        event=dict(post_type='message',message_type='group',self_id=1,user_id=2,group_id=3,message_id=4,time=0,message=[{'type':'text','data':{'text':'before'}},{'type':'at','data':{'qq':'1'}},{'type':'reply','data':{'id':'9'}},{'type':'image','data':{'file':'remote.png'}},{'type':'text','data':{'text':'after'}}])
        value=normalize(event)
        self.assertEqual([x['type'] for x in value['segments']],['text','at','reply','image','text'])
        self.assertEqual(value['mentions'],['1']);self.assertEqual(value['reply_to'],'9')
        self.assertIsNone(normalize({**event,'user_id':1}))

    async def test_close_during_handshake_does_not_enter_receive_loop(self):
        requested=asyncio.Event();release=asyncio.Event()
        async def handshake(connection,request):
            requested.set();await release.wait()
        async def handler(ws):await ws.wait_closed()
        server=await websockets.serve(handler,'127.0.0.1',0,process_request=handshake)
        client=NapCatClient({'url':f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}','bot_id':'b'},'',lambda *args:None)
        task=asyncio.create_task(client.run())
        try:
            await asyncio.wait_for(requested.wait(),2)
            await client.close();release.set()
            await asyncio.wait_for(task,2)
            self.assertFalse(client.stats['online']);self.assertIsNone(client.socket)
        finally:
            release.set();task.cancel();await asyncio.gather(task,return_exceptions=True)
            server.close();await server.wait_closed()
