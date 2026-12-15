// QA control: deliberately call the unchanged reader *without* the new admission check.
import {readFileSync} from 'node:fs';import {isDeepStrictEqual} from 'node:util';
import {lookupFollowup} from '/copies/followup-work.mjs';
const rows=JSON.parse(readFileSync(0,'utf8'));let matched=0;
try{for(const row of rows){const {recordId,...q}=row;const actual=lookupFollowup('/copies/current.sqlite',q);if(!isDeepStrictEqual(actual,row))throw Error('UNMATCHED');matched++}
console.log(JSON.stringify({status:'matched',matched}));}
catch(e){console.log(JSON.stringify({status:e.code==='ERR_SQLITE_ERROR'&&String(e.message).includes('no such column: due')?'old_column_unavailable':'unexpected',matched}));process.exitCode=2}
