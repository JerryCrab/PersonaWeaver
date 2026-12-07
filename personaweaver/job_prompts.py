"""集中版本库提供提取模板，调用者必须传入任务冻结快照。"""
def prompt(job, stage, commits, templates):
    from .memory_contract import prompt_contract
    return {'write_memory_contract':prompt_contract(stage), 'job_id':job['operation_id'], 'phase':stage,
            'instruction':templates['extract_common'] + templates['extract_'+stage],
            'request':job['payload'], 'prior_commits':commits, 'notice':templates['task_notice']}
