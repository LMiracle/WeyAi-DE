import test from 'node:test';import assert from 'node:assert/strict';
import {afterAnchor} from '../../../de-client/transport/window.mjs';
const scope={org:'A',employee:'sales',room:'direct-a'}, anchor={...scope,id:'m42',seq:42};const rows=[{id:'old',sequence:40},{id:'m42',sequence:42},{id:'echo',sequence:44},{id:'new',sequence:46}];
test('uses the same native anchor, not text/date or arbitrary history',()=>{assert.deepEqual(afterAnchor(scope,anchor,rows).map(x=>x.id),['echo','new'])});
test('missing, foreign, changed, repeated, unordered or missing native sequence stops catch-up',()=>{for(const [a,r] of [[null,rows],[{...anchor,room:'b'},rows],[{...anchor,org:'B'},rows],[{...anchor,employee:'other'},rows],[{...anchor,seq:41},rows],[anchor,rows.slice(2)],[anchor,[...rows,rows[1]]],[anchor,[...rows].reverse()],[anchor,[...rows,{id:'x',sequence:null}]]])assert.throws(()=>afterAnchor(scope,a,r),/HISTORY_UNVERIFIED/)});
