import test from 'node:test';
import assert from 'node:assert/strict';
import {currentDirectRecipient} from '../../../de-client/conversation/current-authority.mjs';
const h={id:'person',kind:'human'}, a={id:'worker',kind:'agent'};
const scope={employeeId:a.id,recipientId:h.id,activePeople:[a,h],members:[h,a],assigned:[a]};
test('a live and unambiguous human/employee DM admits the stored recipient',()=>assert.equal(currentDirectRecipient(scope),true));
test('former member still present in history, missing device assignment, group, duplicate and malformed inputs deny',()=>{for(const patch of [{activePeople:[a]},{assigned:[]},{members:[h,a,h]},{activePeople:[a,h,h]},{recipientId:a.id},{members:null},{assigned:[a,a]},{recipientId:'- invalid'}])assert.equal(currentDirectRecipient({...scope,...patch}),false)});
