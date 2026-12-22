// Private stdin from the bound client, never accept a model-selected target.
import {readFileSync} from 'node:fs';
import {routeFrozenGroup} from './frozen-routing.mjs';
const {route,scope,author,agents,body,freeAddress,openRoom,colleague}=JSON.parse(readFileSync(0,'utf8'));
const members=[{id:author,kind:'human'},...agents.map(id=>({id,kind:'agent'}))];
const room={orgId:scope.workspace,id:scope.group,members};
const event={orgId:scope.workspace,groupId:scope.group,kind:'text',authorId:author,text:body};
const decision=routeFrozenGroup(Buffer.from(route,'base64'),scope,room,event,{colleague,openRoom:openRoom===true,clauseIndices:true,namedMentions:true,freeAddress:freeAddress===true});
process.stdout.write(JSON.stringify(decision));
