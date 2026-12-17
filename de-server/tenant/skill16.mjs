import {sign,verify,createPrivateKey,createPublicKey} from 'node:crypto';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

function bytes(p){
  const {tenant,employee,revision,version,body}=p;
  if(Object.keys(p).sort().join(',')!=='body,employee,revision,tenant,version' ||
     ![tenant,employee].every(v=>typeof v==='string' && /^[A-Za-z0-9_-]{1,128}$/.test(v)) ||
     !Number.isSafeInteger(revision)||revision<1||typeof version!=='string'||
     !/^[1-9]\d{0,3}\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})$/.test(version)||['1.0.0','1.1.0'].includes(version)||
     typeof body!=='string'||!body.trim()||body.length>6000||!body.isWellFormed()||/\r|\x00|^---/m.test(body))throw Error('SCHEMA');
  return Buffer.from(JSON.stringify(['de16:sales-handoff:text:v1',tenant,employee,revision,version,body]));
}
export function issue(p,key){
  if(key.asymmetricKeyType!=='ed25519')throw Error('KEY');
  return {...p,signature:sign(null,bytes(p),key).toString('base64')};
}
export function validate(packet,scope,key){
  const {signature,...p}=packet;
  if(key.asymmetricKeyType!=='ed25519'||typeof signature!=='string'||Buffer.from(signature,'base64').toString('base64')!==signature||
     !verify(null,bytes(p),key,Buffer.from(signature,'base64')))throw Error('SIGNATURE');
  for(const k of ['tenant','employee','revision'])if(p[k]!==scope[k])throw Error('SCOPE');
  return p;
}
if(import.meta.url===pathToFileURL(process.argv[1]).href){
  const [mode,file,out]=process.argv.slice(2);
  try{
    const data=JSON.parse(readFileSync(0,'utf8'));
    if(mode==='issue')writeFileSync(out,JSON.stringify(issue(data,createPrivateKey(readFileSync(file)))),{flag:'wx',mode:0o600});
    else if(mode==='verify')validate(data.packet,data.scope,createPublicKey(readFileSync('/run/secrets/skill_issuer.pem')));
    else throw Error('MODE');
  }catch{console.error('SKILL_REJECTED');process.exitCode=1;}
}
