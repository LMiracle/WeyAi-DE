// Explicit cooperative entry; G01 does not load this policy.
import {readFileSync} from 'node:fs';
import {cooperation} from './cooperation.mjs';
import {runDevice} from './g01-device.mjs';
try{const groupPolicy=cooperation(JSON.parse(readFileSync('/cfg/cooperation.json','utf8')));await runDevice({groupPolicy});}
catch(e){console.log(JSON.stringify({event:'stopped',code:/^[A-Z_]{3,40}$/.test(e.message)?e.message:'COOP_FAILED'}));process.exitCode=2}
