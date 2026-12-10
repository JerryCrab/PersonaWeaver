import test from 'node:test';
import assert from 'node:assert/strict';
import {rememberTimes,displayField,displayValue} from '../../adapters/web/static/time-display.js';
const utc='2026-01-01T20:30:00Z',local='2026-01-02T02:15:00+05:45';
const naive='2026-01-01T20:30:00',unknown=naive+'（时区未记录，未转换）';
rememberTimes({[utc]:local,[naive]:unknown,'0':'1970-01-01T05:30:00+05:30','17':'numeric must not leak'});
// The two readable renderers recurse after calling displayField on each object key.
function readable(v){if(Array.isArray(v))return v.map(readable);if(v&&typeof v==='object')return Object.fromEntries(Object.entries(v).map(([k,x])=>[k,readable(displayField(k,x))]));return v}
test('period endpoints agree in recursive readable and JSON views without mutating raw history',()=>{
 const raw={events:[{period:{start:utc,end:utc,text:utc}}],dates:{period:{start:'2026-01-01',end:naive}},positions:{start:0,end:17},unrelated:{start:utc,end:naive},text:utc};
 const before=JSON.stringify(raw),expected=structuredClone(raw);
 expected.events[0].period.start=local;expected.events[0].period.end=local;expected.dates.period.end=unknown;
 assert.deepEqual(readable(raw),expected);assert.deepEqual(displayValue(raw),expected);assert.equal(JSON.stringify(raw),before);
});
test('no generic start/end conversion, numeric position conversion, or malformed container coercion',()=>{
 for(const value of [null,17,'text',[utc]])assert.deepEqual(displayField('period',value),value);
 assert.deepEqual(displayField('period',{start:0,end:17}),{start:0,end:17});
 assert.equal(displayField('start',utc),utc);assert.equal(displayField('end',naive),naive);
 assert.equal(displayField('timestamp',utc),local);assert.equal(displayField('time',0),'1970-01-01T05:30:00+05:30');
});
