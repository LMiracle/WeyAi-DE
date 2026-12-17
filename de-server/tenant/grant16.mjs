// Dedicated slot wrapping key, never the shared IM/control bearer. Only ciphertext crosses HTTP.
import {createCipheriv,createDecipheriv,createHmac,randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const aad=scope=>Buffer.from(JSON.stringify(['de16:grant:1',...scope]));
export function seal(key,scope,secret){
  const iv=randomBytes(12),c=createCipheriv('aes-256-gcm',key,iv);
  c.setAAD(aad(scope));
  const data=Buffer.concat([c.update(secret,'ascii'),c.final()]);
  return {iv:iv.toString('base64'),data:data.toString('base64'),tag:c.getAuthTag().toString('base64')};
}
export function open(key,scope,{iv,data,tag}){
  const c=createDecipheriv('aes-256-gcm',key,Buffer.from(iv,'base64'),{authTagLength:16});
  c.setAAD(aad(scope));c.setAuthTag(Buffer.from(tag,'base64'));
  return Buffer.concat([c.update(Buffer.from(data,'base64')),c.final()]).toString('ascii');
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  try{
    const {scope,packet,apiKey,fingerprint}=JSON.parse(readFileSync(0,'utf8'));
    const key=readFileSync('/run/secrets/de_slot_wrap');
    if(key.length!==32)throw Error();
    if(['employee','verify'].includes(process.argv[2])){
      const verify=process.argv[2]==='verify';
      const secret=verify?open(key,scope,packet):apiKey;
      if(typeof secret!=='string'||!/^[!-~]{8,4096}$/.test(secret))throw Error();
      const macKey=createHmac('sha256',key).update('de16:employee-key-index:1').digest();
      const digest=createHmac('sha256',macKey).update(secret).digest('hex');
      if(verify){
        if(digest!==fingerprint)throw Error();
        process.stdout.write('ok');
      }else process.stdout.write(JSON.stringify({packet:seal(key,scope,secret),fingerprint:digest}));
    }else if(process.argv[2]==='seal'){
      const secret=readFileSync('/run/secrets/de_provider','utf8').replace(/[\r\n]+$/,'');
      if(!/^[!-~]{8,4096}$/.test(secret))throw Error();
      process.stdout.write(JSON.stringify(seal(key,scope,secret)));
    }else if(process.argv[2]==='open')process.stdout.write(open(key,scope,packet));else throw Error();
  }catch{process.exitCode=1;}
}
