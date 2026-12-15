// Local development signer. Only the trusted host supplies the directory and operation.
// In particular, sign never creates a missing identity and never emits a private key.
import { generateKeyPairSync, createPrivateKey, createPublicKey, sign } from 'node:crypto';
import { mkdirSync, writeFileSync, readFileSync, lstatSync, realpathSync } from 'node:fs';
import { join,resolve } from 'node:path';
try {
  const [op,dir]=process.argv.slice(2);if(!['enroll','sign'].includes(op)||resolve(dir)!==dir)throw Error();
  const path=join(dir,'ed25519.pk8');
  if(op==='enroll'){
    mkdirSync(dir,{mode:0o700,recursive:true});
    try {const {privateKey}=generateKeyPairSync('ed25519');writeFileSync(path,privateKey.export({type:'pkcs8',format:'der'}),{flag:'wx',mode:0o600});}
    catch(e){if(e.code!=='EEXIST')throw e;}
  }
  const s=lstatSync(path);if(realpathSync(path)!==path||!s.isFile()||s.nlink!==1||s.size>256||(process.platform!=='win32'&&(s.mode&0o077)))throw Error();
  const key=createPrivateKey({key:readFileSync(path),format:'der',type:'pkcs8'});if(key.asymmetricKeyType!=='ed25519')throw Error();
  const pub=createPublicKey(key).export({format:'jwk'});const out={public:Buffer.from(pub.x,'base64url').toString('hex')};
  if(op==='sign'){const data=readFileSync(0);if(!data.length||data.length>192000)throw Error();out.signature=sign(null,data,key).toString('hex');}
  console.log(JSON.stringify(out));
} catch {console.error('SIGNER_UNAVAILABLE');process.exitCode=2;}
