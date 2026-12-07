"""管理员明确触发的合成请求；不接触业务会话、工具或真实群。"""
import json
import os
import urllib.request
import urllib.error

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def check(model,instruction):
    key=os.environ.get(model['api_key_env'])
    if not key:return dict(status='missing_environment',environment=model['api_key_env'],protocol=model['protocol'])
    request=urllib.request.Request(model['base_url'].rstrip('/')+'/responses',data=json.dumps({'model':model['id'],'input':instruction,'max_output_tokens':min(512,model['max_tokens']),'store':False}).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    try:
        with urllib.request.build_opener(NoRedirect).open(request,timeout=8) as response:
            data=json.loads(response.read(1048576))
        valid=data.get('object')=='response' and isinstance(data.get('output'),list)
        return dict(status='verified' if valid else 'invalid_response',protocol=model['protocol'],model=model['id'],scope='合成 HTTP Responses 请求；不证明工具/图片/群发送，未创建业务会话')
    except urllib.error.HTTPError as error:return dict(status='http_error',http_status=error.code)
    except Exception:return dict(status='connection_failed')
