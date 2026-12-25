// Dedicated slot wrapping key, never the shared IM/control bearer. Only ciphertext crosses HTTP.
import {createPrivateKey,createPublicKey,generateKeyPairSync,diffieHellman,hkdfSync,createCipheriv,createDecipheriv,createHmac,randomBytes,createHash,timingSafeEqual} from 'node:crypto';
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
// Remote workers never receive the server wrap. Node-local 32-byte wrap remains on site.
function recipient(wrap){
  const seed=createHmac('sha256',wrap).update('de-node:recipient:v1').digest();
  return createPrivateKey({format:'der',type:'pkcs8',key:Buffer.concat([Buffer.from('302e020100300506032b656e04220420','hex'),seed])});
}
function publicId(privateKey){return createPublicKey(privateKey).export({format:'der',type:'spki'}).subarray(-32).toString('hex')}
function derive(privateKey,peer,scope){
  if(!/^[0-9a-f]{64}$/.test(peer))throw Error();
  const publicKey=createPublicKey({format:'der',type:'spki',key:Buffer.from('302a300506032b656e032100'+peer,'hex')});
  return hkdfSync('sha256',diffieHellman({privateKey,publicKey}),aad(scope),'de-node:grant:v1',32);
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  try{
    const {scope,packet,apiKey,fingerprint,target,key_sha256}=JSON.parse(readFileSync(0,'utf8'));
    const key=readFileSync('/run/secrets/de_slot_wrap');
    if(key.length!==32)throw Error();
    if(process.argv[2]==='public')process.stdout.write(publicId(recipient(key)));
    else if(process.argv[2]==='rewrap'){
      const {privateKey}=generateKeyPairSync('x25519');
      const secret=open(key,scope,packet);
      process.stdout.write(JSON.stringify({...seal(derive(privateKey,target,scope),scope,secret),ephemeral:publicId(privateKey)}));
    }else if(['employee','verify','verify-kb'].includes(process.argv[2])){
      const verify=process.argv[2]!=='employee';
      const secret=verify?open(key,scope,packet):apiKey;
      if(typeof secret!=='string'||!/^[!-~]{8,4096}$/.test(secret))throw Error();
      const macKey=createHmac('sha256',key).update('de16:employee-key-index:1').digest();
      const digest=createHmac('sha256',macKey).update(secret).digest('hex');
      if(verify){
        if(typeof fingerprint!=='string'||!timingSafeEqual(Buffer.from(digest),Buffer.from(fingerprint)))throw Error();
        if(process.argv[2]==='verify-kb'){
          if(typeof key_sha256!=='string'||!/^[0-9a-f]{64}$/.test(key_sha256)||
             !timingSafeEqual(createHash('sha256').update(secret,'ascii').digest(),Buffer.from(key_sha256,'hex')))throw Error();
        }
        process.stdout.write('ok');
      }else process.stdout.write(JSON.stringify({packet:seal(key,scope,secret),fingerprint:digest}));
    }else if(process.argv[2]==='seal'){
      const secret=readFileSync('/run/secrets/de_provider','utf8').replace(/[\r\n]+$/,'');
      if(!/^[!-~]{8,4096}$/.test(secret))throw Error();
      process.stdout.write(JSON.stringify(seal(key,scope,secret)));
    }else if(process.argv[2]==='open')process.stdout.write(open(Object.hasOwn(packet,'ephemeral')?derive(recipient(key),packet.ephemeral,scope):key,scope,packet));else throw Error();
  }catch{process.exitCode=1;}
}