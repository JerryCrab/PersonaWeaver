"""Display absolute instants in the service host timezone; never rewrite storage."""
import json
import re
from datetime import datetime, timezone

FIELDS = frozenset(('timestamp','time','created_at','updated_at','started_at','finished_at',
                    'completed_at','last_seen_at','expires_at','observed_at','received_at',
                    'sent_at','deleted_at','revoked_at','period_start','period_end'))
_DATE_TIME = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}')
UNKNOWN = '（时区未记录，未转换）'


def local_time(value):
    """ISO timestamps or explicitly supplied Unix milliseconds; dates are not instants."""
    try:
        if type(value) in (int, float):
            instant = datetime.fromtimestamp(value / 1000, timezone.utc)
        elif isinstance(value, str) and _DATE_TIME.match(value):
            instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if instant.tzinfo is None:
                return value + UNKNOWN
        else:
            return value
        # No fixed current offset: libc applies the host zone's rules at this instant.
        return instant.astimezone().isoformat()
    except (ValueError, OverflowError, OSError):
        return value


def project(value):
    """Only structured temporal fields; free text, IDs and counters remain untouched."""
    if isinstance(value, list):return [project(v) for v in value]
    if not isinstance(value, dict):return value
    return {k:(local_time(v) if k in FIELDS and not isinstance(v,(dict,list))
               else {p:local_time(t) for p,t in v.items()} if k=='period' and isinstance(v,dict)
               else project(v)) for k,v in value.items()}


def display_catalog(value):
    """Sidecar for browser presentation; raw API objects and exported bytes stay intact."""
    result = {}
    def walk(v, depth=0):
        if depth>40:return
        if isinstance(v,dict):
            for k,x in v.items():
                if k in FIELDS and type(x) in (str,int,float):
                    shown=local_time(x)
                    if shown!=x:result[str(x)]=shown
                walk(x,depth+1)
        elif isinstance(v,list):
            for x in v:walk(x,depth+1)
        elif isinstance(v,str):
            # History stores protocol blocks/JSON columns as strings. Inspect, never mutate.
            if v.startswith(('{','[')):
                try:walk(json.loads(v),depth+1)
                except (ValueError,RecursionError):pass
            elif _DATE_TIME.match(v):
                shown=local_time(v)
                if shown!=v:result[v]=shown
    walk(value)
    return result
