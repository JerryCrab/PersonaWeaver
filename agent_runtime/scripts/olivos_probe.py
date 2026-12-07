"""只导入宿主库；网络发送函数完全替换，不启动 OlivOS 或登录 QQ。"""
import json
from unittest.mock import patch
import OlivOS
from DeepSeekRP.agent_runtime.tests.support.p0.bridge import HostBridge, olivos_bot_sender

calls = []
bot = OlivOS.API.bot_info_T(id=101, host='http://127.0.0.1', port=1,
    platform_sdk='onebot', platform_platform='qq', platform_model='default')
bridge = HostBridge({'101': olivos_bot_sender(OlivOS, bot)})
generation = bridge.handshake(1, True)['generation']

def capture(api):
    calls.append({'group_id': api.data.group_id, 'message': api.data.message})
    # 即使模拟底层 API 响应存在，公开 send 也没有返回路径。
    api.res = type('Response', (), {'text': '{"status":"ok","data":{"message_id":777}}'})()

with patch.object(OlivOS.onebotSDK.api.send_msg, 'do_api', capture):
    result = bridge.send('delivery-1', '101', '202', 'synthetic host send', generation)
    bridge.send('delivery-1', '101', '202', 'synthetic host send', generation)
assert len(calls) == 1, calls
assert result['status'] == 'unknown' and result['host_accepted']
print(json.dumps({'library_only': True, 'network_mocked': True, 'calls': calls, 'receipt': result}, ensure_ascii=False))
