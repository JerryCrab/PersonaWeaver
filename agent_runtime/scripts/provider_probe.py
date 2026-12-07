"""显式运行的小规模 Responses 探针；凭据只在内存中读取，不输出异常正文。"""
import argparse
import os
import base64
import io
import json
import re
from pathlib import Path
import urllib.request
import urllib.error
from PIL import Image, ImageDraw


def run(output, files_only=False, model_field=False):
    key = os.environ['PW_MODEL_KEY']
    endpoint = os.environ['PW_PROBE_BASE_URL'].rstrip('/')
    records = []

    def redact(value):
        if isinstance(value, dict):
            return {k: ('<redacted>' if k.lower() in ('authorization', 'api_key', 'token', 'secret') else redact(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [redact(v) for v in value]
        if isinstance(value, str):
            return re.sub(r'(?i)(Bearer\s+)[^\s"<>]+', r'\1<redacted>', value.replace(key, '<redacted>'))
        return value

    def request(label, payload, path='/responses', content_type='application/json'):
        meta = {'probe': label, 'protocol': 'OpenAI Responses / Files multipart', 'method': 'POST', 'endpoint_path': '/v1' + path, 'content_type': content_type}

        raw = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        req = urllib.request.Request(endpoint + path, data=raw, headers={'Authorization': 'Bearer ' + key, 'Content-Type': content_type})
        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                data = json.load(response)
            records.append({**meta, 'status': 200, 'usage': data.get('usage'), 'output': data.get('output'), 'id': data.get('id')})
            return data
        except urllib.error.HTTPError as exc:
            body = exc.read().decode('utf-8', errors='replace')
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = body
            records.append({**meta, 'status': exc.code, 'error_body_redacted': redact(parsed)})
        except (TimeoutError, OSError) as exc:
            records.append({'probe': label, 'error_type': type(exc).__name__})
        return None

    tool = {'type': 'function', 'name': 'probe_echo', 'description': 'Return the supplied synthetic number.', 'parameters': {'type': 'object', 'properties': {'number': {'type': 'integer'}}, 'required': ['number'], 'additionalProperties': False}, 'strict': True}
    base = {'model': 'deepseek-flash', 'max_output_tokens': 700, 'store': False}
    initial = [{'role': 'user', 'content': 'Call probe_echo with number 7. This is an isolated synthetic test.'}]
    r = None if files_only else request('tool', {**base, 'input': initial, 'tools': [tool], 'tool_choice': {'type': 'function', 'name': 'probe_echo'}})
    if r:
        calls = [x for x in r.get('output', []) if x.get('type') == 'function_call']
        if calls:
            replay = initial + r['output'] + [{'type': 'function_call_output', 'call_id': c['call_id'], 'output': '{"number":7}'} for c in calls]
            request('tool_reasoning_replay', {**base, 'input': replay, 'tools': [tool]})
    im = Image.new('RGB', (256, 256), 'white')
    draw = ImageDraw.Draw(im)
    draw.rectangle((15, 15, 110, 110), fill='red')
    draw.ellipse((140, 140, 240, 240), fill='blue')
    data = io.BytesIO(); im.save(data, format='PNG'); png = data.getvalue()
    image_input = [{'role': 'user', 'content': [{'type': 'input_text', 'text': 'Name the two colored shapes and their positions.'}, {'type': 'input_image', 'image_url': 'data:image/png;base64,' + base64.b64encode(png).decode()}]}]
    r = None if files_only else request('image', {**base, 'input': image_input})
    if r:
        request('image_followup', {**base, 'input': image_input + r.get('output', []) + [{'role': 'user', 'content': 'Without a new picture: what color and shape was in the lower right?'}]})
    boundary = 'pw-p0-synthetic-file'
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nvision\r\n--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="synthetic.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + png + f'\r\n--{boundary}--\r\n'.encode())
    if model_field:
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\ndeepseek-flash\r\n'.encode() + body)
    r = request('files_upload_vision_with_model' if model_field else 'files_upload_vision', body, '/files', 'multipart/form-data; boundary=' + boundary)
    records[-1]['multipart_fields'] = {'purpose': 'vision', 'filename': 'synthetic.png', 'file_media_type': 'image/png', 'file_bytes': len(png)}
    if model_field:
        records[-1]['multipart_fields']['model'] = 'deepseek-flash'
        records[-1]['nonstandard_parameter_diagnostic'] = True
    if r is None and not model_field:
        # 仅改变同一端点的 purpose，用于区分参数拒绝与路由拒绝，不换模型/协议。
        alternate = body.replace(b'\r\nvision\r\n', b'\r\nuser_data\r\n')
        r = request('files_upload_user_data', alternate, '/files', 'multipart/form-data; boundary=' + boundary)
        records[-1]['multipart_fields'] = {'purpose': 'user_data', 'filename': 'synthetic.png', 'file_media_type': 'image/png', 'file_bytes': len(png)}
    if r and r.get('id'):
        request('files_reference', {**base, 'input': [{'role': 'user', 'content': [{'type': 'input_text', 'text': 'Name the colored shapes.'}, {'type': 'input_image', 'file_id': r['id']}]}]})
    Path(output).write_text(json.dumps({'route': endpoint, 'model': 'deepseek-flash', 'protocol': 'Responses', 'layer': 'direct HTTP; dsh integration separately required', 'records': records}, ensure_ascii=False, indent=2))
    print(json.dumps([{'probe': x['probe'], 'status': x.get('status'), 'error_type': x.get('error_type')} for x in records]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--files-only', action='store_true')
    parser.add_argument('--model-field', action='store_true')
    args = parser.parse_args()
    run(args.output, args.files_only, args.model_field)
