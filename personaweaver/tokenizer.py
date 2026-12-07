"""版本化确定性词法：技术词、中文短语与双字；单字不独立召回。"""
import re
import unicodedata
# 索引规范化版本；recall 据此标识索引词法格式，STOP 过滤常见低信息词。
NORMALIZER_VERSION=1
STOP=frozenset(('的','了','这个','那个','我们','你们','什么','怎么'))


# 对任意输入转字符串、NFKC 兼容归一化并折叠大小写，索引与查询共用。
def normalize(text):return unicodedata.normalize('NFKC',str(text)).casefold()


# 提取技术词/中文连续串及中文双字，保持首次出现顺序去重；limit=0 返回全部。
def terms(text,limit=0):
    result=[]
    for token in re.findall(r'[a-z0-9_]+(?:[.+/#:\-][a-z0-9_]+)*|[\u3400-\u9fff]+',normalize(text)):
        # 技术词保留分隔符组合；中文保留多字整串和所有双字，不把单汉字独立召回。
        values=[token]
        if re.fullmatch(r'[\u3400-\u9fff]+',token):
            values=([token] if len(token)>1 else [])+[token[i:i+2] for i in range(len(token)-1)]
        result.extend(v for v in values if v not in STOP)
    unique=tuple(dict.fromkeys(result))
    return unique[:limit] if limit else unique
