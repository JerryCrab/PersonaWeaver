"""产品模板唯一存储；快照绑定首次使用，编辑不会重写已有请求。"""
import json
from pathlib import Path
from .storage import Conflict, encode, now

DEFAULTS = json.loads(Path(__file__).with_name('prompt_defaults.json').read_text())
EPOCH = ('context_protocol','context_environment_notice','context_extract_notice', 'system_rules', 'persona_interest', 'persona_safety')
PURPOSES = {'persona_evolution':'压缩后共享核心人格演化（按阶段冻结）','context_environment_notice':'冻结环境角色说明','context_extract_notice':'冻结提取分支角色说明','context_protocol':'v4.0.1元任务与消息协议','system_rules':'旧版system规则（v4.0.1不使用，保留原文）','persona_interest':'人格兴趣引导','persona_safety':'人格安全引导',
'extract_common':'提取公共说明','extract_event':'事件提取','extract_profile':'人物提取','extract_knowledge':'知识提取',
'summary':'轮换总结','task_notice':'提取任务数据边界','continuation':'预算暂停后的接续','reminder':'必须回复的补提醒',
'memory_change':'记忆变更通知','knowledge_read':'部分知识读取说明','rotation_request':'自动轮换更新意图',
'connection_check':'显式合成连通检查','job_result':'任务结果通知'}


def initialize(c, *, legacy):
    """仅 Database 的建表事务调用；已存在 P5 表的库永不按 attempt 猜测旧任务。"""
    for name, text in DEFAULTS.items():
        c.execute('INSERT OR IGNORE INTO prompt_versions VALUES(?,1,?,?)', (name,text,now()))
    if not c.execute("SELECT 1 FROM schema_meta WHERE key='p5_prompt_migration'").fetchone():
        if legacy:
            # 只迁移此次升级边界之前已使用的 P4 任务/epoch/计划。
            for row in c.execute('SELECT job_id FROM extraction_tasks WHERE attempt>0').fetchall():
                c.execute('INSERT OR IGNORE INTO prompt_bindings VALUES(?,?,?,?)',('job:'+row[0],encode({k:1 for k in DEFAULTS}),encode(DEFAULTS),now()))
            for row in c.execute('SELECT session_id FROM epoch_personas').fetchall():
                c.execute('INSERT OR IGNORE INTO prompt_bindings VALUES(?,?,?,?)',('epoch:'+row[0],encode({k:1 for k in DEFAULTS}),encode(DEFAULTS),now()))

            for row in c.execute("SELECT operation_id,plan_json FROM recall_batches WHERE status='planned'").fetchall():
                plan=json.loads(row['plan_json'])
                if 'instruction' not in plan:
                    plan['instruction']=DEFAULTS['memory_change']
                    c.execute('UPDATE recall_batches SET plan_json=? WHERE operation_id=?',(encode(plan),row['operation_id']))
        c.execute("INSERT INTO schema_meta VALUES('p5_prompt_migration',?)", ('p4_defaults' if legacy else 'p5_existing_or_new',))


class Prompts:
    def __init__(self, db):
        self.db = db

    def get(self):
        with self.db.transaction(read_only=True) as c:
            items=[dict(r) for r in c.execute('SELECT name,max(revision) AS revision,text FROM prompt_versions GROUP BY name ORDER BY name')]
            bindings=[dict(r) for r in c.execute('SELECT owner,versions_json FROM prompt_bindings ORDER BY rowid DESC LIMIT 200')]
        for item in items:
            item['effect']='仅保留旧模板，新合同使用context_protocol' if item['name']=='system_rules' else '新 epoch' if item['name'] in EPOCH else '新任务/新操作首次使用；重试沿用冻结版本'
            item['default_text']=DEFAULTS[item['name']]
            item['variables']=[]
            item['contract_version']=3
            item['contract_review_required']=item['text']!=DEFAULTS[item['name']]
            item['contract_notice']='自定义/旧模板保留不覆盖；请对照v4.0.3工具合同审查，仅新任务/epoch使用保存后的版本。' if item['contract_review_required'] else ''
            item['purpose']=PURPOSES[item['name']]
        return dict(items=items,bindings=bindings)

    def save(self,name,text,revision):
        if name not in DEFAULTS or not isinstance(text,str) or not text.strip() or len(text)>30000:
            raise ValueError('invalid_prompt')
        # 目前模板均为纯文字；禁止编辑器误以为未实现的变量会自动替换。
        if '{{' in text or '${' in text:raise ValueError('prompt_variables_not_supported')
        with self.db.transaction() as c:
            old=c.execute('SELECT max(revision) FROM prompt_versions WHERE name=?',(name,)).fetchone()[0]
            if type(revision) is not int or old!=revision:raise Conflict('prompt_revision_conflict')
            c.execute('INSERT INTO prompt_versions VALUES(?,?,?,?)',(name,revision+1,text,now()))
        return self.get()

    def freeze(self,owner,connection=None):
        def bind(c):
            for name,text in DEFAULTS.items():
                c.execute('INSERT OR IGNORE INTO prompt_versions VALUES(?,1,?,?)',(name,text,now()))
            row=c.execute('SELECT * FROM prompt_bindings WHERE owner=?',(owner,)).fetchone()
            if not row:
                rows=c.execute('SELECT name,max(revision) AS revision,text FROM prompt_versions GROUP BY name').fetchall()
                versions={r['name']:r['revision'] for r in rows}; texts={r['name']:r['text'] for r in rows}
                c.execute('INSERT INTO prompt_bindings VALUES(?,?,?,?)',(owner,encode(versions),encode(texts),now()))
                return texts
            return json.loads(row['texts_json'])
        if connection is not None:return bind(connection)
        with self.db.transaction() as c:return bind(c)

    def current(self,name):
        with self.db.transaction(read_only=True) as c:
            return c.execute('SELECT text FROM prompt_versions WHERE name=? ORDER BY revision DESC LIMIT 1',(name,)).fetchone()[0]
