"""Safe model-visible authorization details: never interpolate chat text or credentials."""
from .memory_contract import WRITE_TOOLS

class WriteDenied(PermissionError):
    def __init__(self,tool,role,phase,reason):
        required=WRITE_TOOLS.get(tool,'main')
        role_required='extract' if tool in WRITE_TOOLS else 'main'
        self.detail=dict(code='memory_write_denied',tool=tool,actual_role=role,actual_phase=phase or 'none',required_role=role_required,required_phase=required,reason=reason)
        super().__init__('memory_write_denied: actual_role='+role+' actual_phase='+str(phase or 'none')+' required_role='+role_required+' required_phase='+required+' reason='+reason)


_RECOVERY = {
 "invalid_card_parameters": "请提供启动目录中的牌堆 ID/名称/别名及正整数 count。",
 "unknown_deck": "请使用启动时加载的 decks.json 目录选择牌堆；不会自动改抽其他牌堆。",
 "card_count_out_of_range": "请将 count 减至所选牌堆张数以内，单次无放回。",
 "card_operation_conflict": "同一 operation 不可改变参数；已完成操作保留原结果，不能重抽冒充重试。",
 "search_excludes_profile_and_id": "搜索仅支持 event/knowledge 且不能同时填写 id；人物请精确读取。",
 "invalid_search_query": "请提供非空且不超过2000字符的检索描述。",
 "invalid_search_limit": "limit 必须为1至50的整数。",
 "invalid_read_parameters": "请按模式填写：浏览 kind/offset，精读 kind/id，搜索 query/kind/limit/offset。",
 "read_before_write_required": "请先精读准确目标 ID，再以返回的 revision 更新；搜索不授予写凭证。",
 "revision_conflict": "请重读准确目标，核对并发变化后再明确重试，不能猜测版本。",
 "unsupported_action": "事件仅支持 create；知识仅支持 create/revoke。",
 "target_not_found": "请读取或搜索已有目标，不编造 ID。",
 "target_already_revoked": "目标已撤销，无需重复撤销。",
 "unresolved_write_failure": "每个失败新增候选须通过 corrects_failures=[对应failure_id] 明确纠正；不相关成功或旧回执重试不能解决。无法纠正则保留阶段失败/部分成功。",
 "invalid_correction_reference": "corrects_failures 只能引用本任务、阶段和写工具返回的未解决 failure_id；失败纠错不解决旧失败，下次须列入全部相关失败 ID。",
 "commit_operation_conflict": "不得复用同一 operation ID 提交不同参数。"
}

def public_error(error):
    code = error if error in _RECOVERY else 'invalid_memory_arguments'
    return code, _RECOVERY.get(code,'请核对工具 schema、允许字段、category/basis、事件时间和授权人物身份，修正后明确重试。')
