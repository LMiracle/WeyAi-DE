import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {lookupFollowup} from './followup-work.mjs';
const rows=JSON.parse(readFileSync(0,'utf8'));
for(const row of rows){const {recordId,...request}=row;assert.deepEqual(lookupFollowup('/work/business.sqlite',request),row)}
console.log(JSON.stringify({matched:rows.map(r=>r.recordId)}));
