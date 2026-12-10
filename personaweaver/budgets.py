"""产品预算：模型能力、日常目标和阶段输出分离；单位均显式。"""
MODEL_WINDOW = 1048576
MODEL_OUTPUT = 393216
MIB = 1024 * 1024

def target(cfg):
    return min(cfg['rotation']['target_tokens'], cfg['model']['context_window'])

def output(cfg, phase='chat'):
    return cfg['model']['max_tokens'] if phase == 'chat' else cfg['execution'][phase + '_output_tokens']

def reserve(cfg):
    return max(output(cfg,p) for p in ('chat','extract','summary')) + cfg['rotation']['reserve_tokens']

def hard(cfg):
    return target(cfg) * cfg['rotation']['hard_percent'] // 100

def upgrade(value):
    """只填缺失字段；旧输出预算分别继承，不自动扩大用户已保存配置。"""
    import copy
    from .config import DEFAULT
    value=copy.deepcopy(value)
    value['model'].setdefault('protocol','openai-responses')
    value['model'].setdefault('max_output_tokens',393216)
    value.setdefault('rotation',copy.deepcopy(DEFAULT['rotation']))
    value['rotation'].setdefault('target_tokens',value['model']['context_window'])
    value.setdefault('execution',dict(DEFAULT['execution'],extract_output_tokens=value['model']['max_tokens'],summary_output_tokens=value['model']['max_tokens']))
    value.setdefault('media',dict(DEFAULT['media'],single_image_bytes=5*MIB,message_image_bytes=8*MIB,download_timeout_seconds=5))
    for key in ('describe_threshold','cache_bytes'):value['media'].setdefault(key,DEFAULT['media'][key])
    value.setdefault('transport',copy.deepcopy(DEFAULT['transport']))
    value.setdefault('recall',copy.deepcopy(DEFAULT['recall']))
    return value

ERROR_CODES = frozenset(('image_description_incomplete','media_recovery_required','image_cache_capacity_exceeded','tail_not_at_complete_boundary','model_request_body_estimate_exceeded','model_request_body_bytes_exceeded','original_image_wire_mismatch','unmeasurable_model_request','original_image_byte_budget_exceeded','context_image_budget_exceeded','model_image_validation_failed','image_dimension_budget_exceeded','model_stream_idle_timeout','model_task_deadline','dsh_deadline_cancelled_or_process_exited','ipc_request_bytes_exceeded'))

def error_code(error):
    return str(error) if str(error) in ERROR_CODES else type(error).__name__
