"""分离传输成功、请求结构与语义效果；缺失字段保持未验证。"""
import json
from pathlib import Path


def cache_observation(usage):
    details = (usage or {}).get('input_tokens_details')
    if not isinstance(details, dict) or 'cached_tokens' not in details:
        return {'state': 'unknown', 'raw_field': 'usage.input_tokens_details.cached_tokens', 'value': None}
    value = details['cached_tokens']
    state = 'zero' if value == 0 else 'nonzero_hit' if isinstance(value, (int, float)) and value > 0 else 'invalid'
    return {'state': state, 'raw_field': 'usage.input_tokens_details.cached_tokens', 'value': value}


def verdict(checks):
    return 'PASS' if all(checks.values()) else 'FAIL'


def evaluate(root):
    p = json.loads((root / 'provider-semantic.json').read_text())
    control = json.loads((root / 'image-negative-control.json').read_text())
    first_followup = control['source_request_index']
    requests = p['requests']
    main_responses = [r for r in p['wireResponses'] if r['request_index'] < p['negative_control_request_index']]
    def images(r):
        return [b for m in r['input'] for b in m.get('content', []) if isinstance(b, dict) and b.get('type') == 'input_image']
    def output_text(output):
        text = []
        for item in output:
            if item.get('type') == 'function_call':
                text.append(json.loads(item['arguments']).get('text', ''))
            else:
                text.extend(b.get('text', '') for b in item.get('content', []))
        return '\n'.join(text)
    image_checks = {
        'historical_image_present_exactly_once': len(images(requests[first_followup])) == 1,
        'same_historical_image_digest': images(requests[first_followup]) == images(requests[first_followup - 1]),
        'expected_label_absent_from_prior_text': 'R8K2' not in json.dumps(requests[first_followup]['input']),
        'new_followup_has_no_image': not any(b.get('type') == 'input_image' for b in requests[first_followup]['input'][-1].get('content', [])),
        'positive_answer_reads_image_only_label': 'R8K2' in output_text(main_responses[first_followup]['output_raw']),
        'negative_control_has_no_images': len(images(control['request_without_history_image'])) == 0,
        'negative_control_same_prior_input_except_images': control['request_without_history_image']['input'] == [{**m, 'content': [b for b in m['content'] if b.get('type') != 'input_image']} if isinstance(m.get('content'), list) else m for m in requests[first_followup]['input']],
        'negative_answer_unknown': output_text(control['response_raw']['output']).strip().lower() == 'unknown',
    }
    tool_pairs = []
    for response in main_responses:
        for call in response.get('output_raw', []):
            if call.get('type') != 'function_call':
                continue
            next_inputs = requests[response['request_index'] + 1]['input']
            results = [x for x in next_inputs if x.get('type') == 'function_call_output' and x.get('call_id') == call['call_id']]
            effects = [d for d in p['deliveries'] if d['operation'].split(':', 1)[1].split('|', 1)[0] == call['call_id']]
            effect = effects[0] if len(effects) == 1 else None
            output = json.loads(results[0]['output']) if len(results) == 1 else {}
            checks = {'paired_result': len(results) == 1, 'exactly_one_mock_delivery': len(effects) == 1,
                      'arguments_equal_effect': bool(effect and effect['text'] == json.loads(call['arguments'])['text']),
                      'result_matches_effect': bool(effect and output.get('message_id') == effect['message_id'] and output.get('status') == 'confirmed')}
            tool_pairs.append({'call_id': call['call_id'], 'request_index': response['request_index'], 'name': call['name'], 'arguments': json.loads(call['arguments']), 'checks': checks, 'status': verdict(checks)})
    actual_reasoning = [(r['request_index'], x) for r in main_responses for x in r.get('output_raw', []) if x.get('type') == 'reasoning']
    replay = []
    for index, item in actual_reasoning:
        matches = [x for x in requests[index + 1]['input'] if x.get('type') == 'reasoning' and x.get('id') == item.get('id')]
        replay.append({'response_request_index': index, 'reasoning_id': item.get('id'), 'same_native_item_replayed': item in matches})
    old = json.loads((root / 'provider-direct.json').read_text())
    cache = [{'source': 'provider-semantic.json', 'request_index': r['request_index'], 'usage_raw': r.get('usage_raw'), **cache_observation(r.get('usage_raw'))} for r in p['wireResponses']]
    cache += [{'source': 'provider-direct.json', 'probe': r['probe'], 'usage_raw': r.get('usage'), **cache_observation(r.get('usage'))} for r in old['records'] if r['probe'] != 'files_upload']
    diagnostic = [r for filename in ['files-diagnostic.json', 'files-model-field-diagnostic.json'] for r in json.loads((root / filename).read_text())['records']]
    result = {
        'image_semantics': {'status': verdict(image_checks), 'checks': image_checks, 'positive_request_index': first_followup, 'negative_control_tool_proposal_executed': False,
                            'excluded_control': 'provider-semantic.json request 8 is contaminated by a prior answer; superseded by image-negative-control.json'},
        'tool_semantics': {'status': 'PASS' if tool_pairs and all(x['status'] == 'PASS' for x in tool_pairs) else 'FAIL', 'pairs': tool_pairs, 'effects': p['deliveries'], 'platform': 'synthetic Mock only; never QQ'},
        'reasoning': {'status': 'UNVERIFIED' if not actual_reasoning else 'PASS' if all(r['same_native_item_replayed'] for r in replay) else 'FAIL', 'actual_blocks': len(actual_reasoning), 'replay': replay},
        'cache_observations': cache,
        'files': {'status': 'FAIL for tested uploads; reuse/expiry UNVERIFIED', 'requests': diagnostic,
                  'classification': 'gateway rejects requests as missing model, including multipart model diagnostic; Files handler reachability and vendor support remain undetermined',
                  'not_proven': ['purpose parameter itself unsupported', 'provider-wide Files unsupported', 'Files file_id reuse or expiry handling'],
                  'default_image_impact': 'Responses/pi-ai verified inline original image history. Each request retransmits historical image bytes. Files-first optimization cannot yet be enabled; no text fallback or protocol switch.'},
    }
    return result


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[3] / 'fixtures/p0'
    result = evaluate(root)
    print(json.dumps({k: v['status'] for k, v in result.items() if isinstance(v, dict) and 'status' in v}, ensure_ascii=False))
