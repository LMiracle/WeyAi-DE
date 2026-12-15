// Contract test uses a disposable core; the Docker suite separately exercises the real one.
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,copyFile,writeFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
test('native identity only; no unsafe failure projection', async()=>{
  const dir=await mkdtemp(join(tmpdir(),'weekly-adapter-'));
  try {
    await copyFile(new URL('../../../de-client/tools/weekly-sales/dsh.mjs',import.meta.url),join(dir,'dsh.mjs'));
    await writeFile(join(dir,'core.mjs'),`export async function readWeeklySales(id,args,opts){
      if (id.sessionId!=='native' || id.callId!=='call' || opts.dataRoot!=='/de-data' || opts.deploymentRoot!=='/de-deployment') throw Error('private path');
      if (args.dataset!=='weekly-sales') throw Object.assign(Error('sensitive path'),{code:'ACCESS_DENIED'});
      return {sales:12,refunds:2,net:10};}`);
    const {apply}=await import(pathToFileURL(join(dir,'dsh.mjs')));
    let t; const agent={id:'native',session:{id:'native'},status:'running'};
    apply({tools:{register:o=>{t=o;}},agents:{get:id=>id==='native'?agent:null,currentInitiator:()=>agent}});
    const exec={agent,callId:'call',signal:new AbortController().signal};
    assert.deepEqual(Object.keys(t.parameters.properties).sort(),['dataset','view']);
    assert.equal(t.parameters.additionalProperties,false);
    assert.deepEqual(await t.execute({dataset:'weekly-sales',view:'total'},exec),{sales:12,refunds:2,net:10});
    await assert.rejects(t.execute({dataset:'other-sales',view:'total'},exec),{message:'ACCESS_DENIED'});
    await assert.rejects(t.execute({dataset:'weekly-sales',view:'total'},{...exec,agent:{...agent}}),{message:'ACCESS_DENIED'});
    await assert.rejects(t.execute({dataset:'weekly-sales',view:'total',sessionId:'native'},{...exec,agent:null}),{message:'ACCESS_DENIED'});
  } finally {await rm(dir,{recursive:true,force:true});}
});
