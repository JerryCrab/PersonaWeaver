// All offsets are supplied by the Python host. Never use the remote browser timezone.
const times=new Map();
const fields=new Set(['timestamp','time','created_at','updated_at','started_at','finished_at','completed_at','last_seen_at','expires_at','observed_at','received_at','sent_at','deleted_at','revoked_at','period_start','period_end']);
export function rememberTimes(values){for(const [key,value] of Object.entries(values||{})){times.delete(key);times.set(key,value)}while(times.size>20000)times.delete(times.keys().next().value)}
export const displayTime=value=>times.get(String(value))??value;
// Only period's temporal endpoints are timestamps; unrelated start/end are positions.
export function displayField(key,value){
 if(fields.has(key))return displayTime(value);
 if(key==='period'&&value&&typeof value==='object'&&!Array.isArray(value))
  return Object.fromEntries(Object.entries(value).map(([k,v])=>[k,(k==='start'||k==='end')&&typeof v==='string'?displayTime(v):v]));
 return value;
}
export function displayValue(value){if(Array.isArray(value))return value.map(displayValue);if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).map(([k,v])=>[k,displayValue(displayField(k,v))]));return value}
export const displayJSON=value=>JSON.stringify(displayValue(value),null,2);
