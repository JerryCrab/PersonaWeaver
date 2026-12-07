"""追加单次无图对照：使用首次追问请求，不能包含该追问已产生的答案。"""
import argparse
import os
import json
import urllib.request
from pathlib import Path

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--evidence', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    evidence = json.loads(Path(args.evidence).read_text())
    index = next(i for i, r in enumerate(evidence['requests']) if 'four-character label' in json.dumps(r['input']))
    control = evidence['requests'][index]
    # 此断言保证不是在已给出答案的工具结果后提问；图片摘要不泄漏标签。
    assert 'R8K2' not in json.dumps(control['input'])
    control['input'] = [{**m, 'content': [b for b in m['content'] if b.get('type') != 'input_image']} if isinstance(m.get('content'), list) else m for m in control['input']]
    control['stream'] = False
    key = os.environ['PW_MODEL_KEY']
    request = urllib.request.Request(os.environ['PW_PROBE_BASE_URL'].rstrip('/') + '/responses', json.dumps(control).encode(), {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=90) as response:
        data = json.load(response)
        status = response.status
    result = {'source_request_index': index, 'protocol': 'OpenAI Responses', 'endpoint_path': '/v1/responses', 'method': 'POST', 'request_without_history_image': control, 'http_status': status, 'response_raw': data,
              'answer_absent_from_text_history': True, 'supersedes': 'provider-semantic.json last control used a post-tool request and was contaminated by the answer'}
    text = json.dumps(result, ensure_ascii=False, indent=2).replace(key, '<redacted>')
    Path(args.output).write_text(text + '\n')
    print(json.dumps({'source_request_index': index, 'http_status': status}))
