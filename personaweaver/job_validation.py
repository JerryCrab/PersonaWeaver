"""提取内容的确定性边界；身份格式检查不冒充事实出处或语义真实性验证。"""
import re


def validate_content(kind, value, people, bot):
    allowed=set(people)|{bot}
    def walk(item):
        if isinstance(item,str):
            if any(person not in allowed for person in re.findall(r'\[人物:([^\]]+)\]',item)):
                raise ValueError('unknown_person_marker')
        elif isinstance(item,dict):
            for child in item.values():walk(child)
        elif isinstance(item,list):
            for child in item:walk(child)
    walk(value)
    if kind=='event':
        participants=value.get('participants',[])
        if any(x not in allowed for x in participants):raise ValueError('invalid_event_participants')
