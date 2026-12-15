// Fixed reader for a frozen plain-file copy; no model, SDK plugin loading, HTTP, or user credential.
import {createReadStream} from 'node:fs';
import {readMountedFile} from './dsh-file-reader.mjs';
const fileHostPath=ref=>{const sha=ref.attachmentId.slice(7);return `/copy/dsh/attachments/v1/files/${sha.slice(0,2)}/${sha}/${ref.name}`};
try{
  const bytes=await readMountedFile({fileHostPath,readFileStream:ref=>createReadStream(fileHostPath(ref),{highWaterMark:65536})});
  process.stdout.write(bytes);
}catch{process.exitCode=2}
