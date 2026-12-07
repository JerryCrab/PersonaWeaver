"""平台原图接入：不可变字节写入持久输入，不读取远端机器的本地路径。"""
import base64
import copy
import hashlib
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def prepare(message, limits=None):
    from .config import DEFAULT
    limits = limits or DEFAULT['media']
    result = copy.deepcopy(message)
    total = 0
    for segment in result['segments']:
        if segment['type'] != 'image':
            continue
        data = segment.get('data', {})
        url = data.get('url') or data.get('file', '')
        if segment.get('inline'):
            raw = base64.b64decode(segment['inline'], validate=True)
        elif isinstance(url, str) and url.startswith('base64://'):
            raw = base64.b64decode(url[9:], validate=True)
        else:
            parsed = urlsplit(str(url))
            if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('image_requires_accessible_http_or_inline')
            with urlopen(Request(url, headers={'User-Agent': 'PersonaWeaver'}), timeout=limits['download_timeout_seconds']) as response:
                raw = response.read(limits['single_image_bytes']+1)
        total += len(raw)
        if total > limits['message_image_bytes'] or len(raw) > limits['single_image_bytes']:
            raise ValueError('original_image_byte_budget_exceeded')
        mime = 'image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else 'image/webp' if raw.startswith(b'RIFF') and raw[8:12] == b'WEBP' else 'image/gif' if raw.startswith((b'GIF87a',b'GIF89a')) else None
        if not mime:
            raise ValueError('unsupported_image')
        segment.clear()
        segment.update(type='image', inline=base64.b64encode(raw).decode(), mime=mime, sha256=hashlib.sha256(raw).hexdigest())
    return result
