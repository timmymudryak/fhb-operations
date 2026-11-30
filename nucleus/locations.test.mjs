import assert from 'node:assert/strict';
import test from 'node:test';
import {comparisonSeries, changeWindow, unpack} from './front/location-report.mjs';

test('report rows preserve zero, absent values and campaign lists',()=>{
  assert.deepEqual(unpack({fields:['cost','county','campaigns'],rows:[[0,null,['one','two']]]}),[{cost:0,county:null,campaigns:['one','two']}]);
});

test('county comparisons include verified empty days, filtered leads and county-level costs outside the display period',()=>{
  const range={start:'2026-11-15',end:'2026-11-21'};
  const metrics=[{date:'2026-11-14',state:'North Carolina',county:'Union',cost:5,conversions:2},
    {date:'2026-11-15',fips:'37179',cost:4,conversions:1},{date:'2026-11-16',cost:9,conversions:3}];
  const conversions=[{date:'2026-11-14',fips:'37179',conversionActionId:'customers/s/conversionActions/7',conversions:2},
    {date:'2026-11-15',fips:'37179',conversionActionId:'8',conversions:4},{date:'2026-11-16',conversionActionId:'7',conversions:3}];
  const ctx=comparisonSeries({metrics,conversions,range,topo:{},settings:{conversionActions:new Set(['7'])}},()=> '37179');
  ctx.performanceDays.add('2026-11-17');
  const totals=changeWindow(ctx,'37179','2026-11-15');
  assert.deepEqual(totals.before,{days:1,cost:5,leads:2,cpl:2.5});
  assert.deepEqual(totals.after,{days:3,cost:4,leads:0,cpl:null});
  assert.deepEqual([...ctx.nationalUnassigned],[['2026-11-16',3]]);
  assert.deepEqual(changeWindow(ctx,'37179','2099-01-01').before,{days:0,cost:null,leads:null,cpl:null});
});
