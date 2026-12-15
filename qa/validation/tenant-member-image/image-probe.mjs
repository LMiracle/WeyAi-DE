// QA producer only. Witness the actual source bytes and returned normalized ref at save time.
import {readFileSync,writeFileSync} from 'node:fs';import {createHash} from 'node:crypto';
export const name='qa-image-receipt';export const inject=['attachments'];const H=b=>createHash('sha256').update(b).digest('hex');
export async function apply(ctx){
 const intent=readFileSync('/intent.json'),i=JSON.parse(intent),raw=readFileSync('/source.png');if(i.representation!=='normalized'||i.source_sha256!==H(raw))throw Error('INTENT');
 const ref=await ctx.attachments.saveImage({mediaType:'image/png',name:'fixture.png',data:raw});
 const witness={intent_sha256:H(intent),source_sha256:H(raw),image:ref};
 const variant=await ctx.attachments.readImageRequest(ref,{width:8,height:4,maxImageBytes:4096,imageTargetBytes:4096});
 const r={ok:true,ref,path:ctx.attachments.imageHostPath(ref),witness,variant:{id:variant.variantId,sha256:H(variant.data),bytes:variant.bytes,width:variant.width,height:variant.height,mediaType:variant.mediaType}};
 writeFileSync('/work/result.json',JSON.stringify(r),{flag:'wx',mode:0o600});
}
