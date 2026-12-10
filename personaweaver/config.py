"""唯一产品配置入口；密钥只保存环境变量名，更新原子落盘。"""
import copy
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit
from .storage import Conflict, encode, fingerprint

DEFAULT = {
    'version': 4, 'enabled': False,
    'rotation': {'target_tokens':262144,'soft_percent':75,'hard_percent':90,'reserve_tokens':8192,'summary_max_chars':12000,'media_count':24,'media_bytes':25165824,'queue_capacity':1000},
    'recall': {'every_messages': 1, 'interval_seconds': 0, 'distance_tokens': 6000, 'distance_messages': 80, 'limit': 8},
    'model': {'protocol': 'openai-responses', 'base_url': 'https://api.deepseek.com/v1', 'id': 'deepseek-flash',
              'api_key_env': 'PW_MODEL_KEY', 'context_window': 1048576, 'max_output_tokens':393216, 'max_tokens': 8192},
    'execution': {'extract_output_tokens':32768,'summary_output_tokens':16384,'stream_idle_seconds':300,'chat_deadline_seconds':600,'extract_deadline_seconds':1800,'summary_deadline_seconds':1800,'rpc_timeout_seconds':30,'cancel_grace_seconds':10},
    'media': {'describe_threshold':3,'cache_bytes':268435456,'single_image_bytes':16777216,'message_image_bytes':25165824,'request_body_bytes':41943040,'download_timeout_seconds':30},
    'transport': {'ws_max_bytes':67108864,'ipc_max_bytes':67108864},
    'napcat': {'enabled': False, 'url': 'ws://127.0.0.1:3001', 'token_env': 'PW_NAPCAT_TOKEN', 'bot_id': ''},
    'bridge': {'enabled': False, 'port': 8766, 'token_env': 'PW_BRIDGE_TOKEN'},
    'permissions': {'master_accounts': []},
    'web': {'host': '127.0.0.1', 'port': 8765, 'worker_count': 4, 'queue_capacity': 32,
            'request_timeout_seconds': 10, 'max_body_bytes': 1048576,
            'auth': {'max_failures': 5, 'lockout_seconds': 300, 'absolute_timeout_seconds': 43200,
                     'idle_timeout_seconds': 1800}},
}


def validate(value):
    def shape(data, sample):
        if not isinstance(data, dict) or set(data) != set(sample):
            raise ValueError('configuration_fields')
        for key, default in sample.items():
            if isinstance(default, dict):
                shape(data[key], default)
            elif type(data[key]) is not type(default):
                raise ValueError('configuration_type')
    shape(value, DEFAULT)
    if value['model']['protocol'] != 'openai-responses':raise ValueError('unsupported_model_protocol')
    from .settings import RANGES
    for path,(low,high) in RANGES.items():
        item=value
        for key in path.split('.'):item=item[key]
        if not low<=item<=high:raise ValueError('configuration_range:'+path)
    if value['version'] != 4:
        raise ValueError('configuration_version_or_persona')
    for path, schemes in ((value['model']['base_url'], ('http', 'https')), (value['napcat']['url'], ('ws', 'wss'))):
        url = urlsplit(path)
        if url.scheme not in schemes or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('invalid_endpoint')
    for env in (value['model']['api_key_env'], value['napcat']['token_env'], value['bridge']['token_env']):
        if not re.fullmatch('[A-Z][A-Z0-9_]{0,99}', env):
            raise ValueError('invalid_secret_environment_name')
    if value['web']['host'] != '127.0.0.1' or not 0 <= value['web']['port'] <= 65535 or not 0 <= value['bridge']['port'] <= 65535:
        raise ValueError('invalid_listen')
    if not 1 <= value['web']['worker_count'] <= 16 or not 1 <= value['web']['queue_capacity'] <= 256:
        raise ValueError('invalid_web_capacity')
    if not 1 <= value['web']['request_timeout_seconds'] <= 60 or not 1024 <= value['web']['max_body_bytes'] <= 4*1024*1024:
        raise ValueError('invalid_web_limits')
    if any(not isinstance(x, str) or not x for x in value['permissions']['master_accounts']):
        raise ValueError('invalid_master_accounts')
    if not 512 <= value['model']['max_tokens'] <= value['model']['max_output_tokens'] <= 393216 or not 512 <= value['model']['context_window'] <= 1048576:
        raise ValueError('invalid_model_limits')
    if any(v <= 0 for v in value['web']['auth'].values()):
        raise ValueError('invalid_auth_limits')
    r = value['recall']
    if not 1 <= r['every_messages'] <= 1000 or not 0 <= r['interval_seconds'] <= 86400 or not 1 <= r['distance_tokens'] <= 1000000 or not 1 <= r['distance_messages'] <= 100000 or not 1 <= r['limit'] <= 50:
        raise ValueError('invalid_recall_settings')
    r=value['rotation']
    if not 10<=r['soft_percent']<r['hard_percent']<=95 or not 256<=r['reserve_tokens']<=100000 or not 100<=r['summary_max_chars']<=30000 or not 1<=r['media_count']<=600 or not 1024<=r['media_bytes']<=67108864 or not 1<=r['queue_capacity']<=10000:
        raise ValueError('invalid_rotation_limits')
    from .budgets import reserve, hard, MIB
    if reserve(value)+512 > hard(value):raise ValueError('stage_output_and_prompt_leave_no_input_budget')
    if max(value['execution'][p+'_output_tokens'] for p in ('extract','summary'))>value['model']['max_output_tokens']:raise ValueError('stage_output_exceeds_model_capacity')
    m=value['media'];t=value['transport']
    if m['single_image_bytes']>m['message_image_bytes']:raise ValueError('single_image_exceeds_message_budget')
    if 4*((m['message_image_bytes']+2)//3)+MIB>m['request_body_bytes']:raise ValueError('base64_leaves_no_request_headroom')
    if min(t.values())<4*((m['message_image_bytes']+2)//3)+2*MIB:raise ValueError('transport_cannot_carry_message_budget')
    if value['execution']['stream_idle_seconds']>min(value['execution'][p+'_deadline_seconds'] for p in ('chat','extract','summary')):raise ValueError('idle_exceeds_task_deadline')
    return value


class ConfigService:
    def __init__(self, path):
        self.path, self.lock = Path(path), threading.RLock()
        if not self.path.exists():
            self._write(copy.deepcopy(DEFAULT))
        value = json.loads(self.path.read_text())
        original=copy.deepcopy(value)
        self.legacy_persona = value.pop('persona', None)
        from .budgets import upgrade
        value = upgrade(value)
        self.value = validate(value)
        self.needs_upgrade=original!=value

    def finalize_persona_import(self):
        # 只在旧原文已经持久入库后移除旧配置字段；失败可重复导入。
        if self.needs_upgrade:self._write(self.value)

    def _write(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        with open(temporary, 'w', encoding='utf8') as stream:
            os.chmod(temporary, 0o600)
            stream.write(encode(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)

    def get(self):
        with self.lock:
            return copy.deepcopy(self.value)

    def snapshot(self):
        value = self.get()
        return {'value': value, 'revision': fingerprint(value)}

    def update(self, value, expected):
        validate(value)
        with self.lock:
            if fingerprint(self.value) != expected:
                raise Conflict('configuration_conflict')
            self._write(value)
            self.value = copy.deepcopy(value)
        return self.snapshot()
