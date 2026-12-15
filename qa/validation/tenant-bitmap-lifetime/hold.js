// Test observer only: no alteration to a request, response bytes, or product bundle.
(() => {
 const path=__FIXTURE_PATH__, orig=Response.prototype.blob, create=URL.createObjectURL.bind(URL), revoke=URL.revokeObjectURL.bind(URL);
 let armed=null, active=null;const events=[],urls=[];
 function org(){return localStorage.getItem('cumora.auth.company')}
 const gate={events,urls,arm(id){if(active||armed)throw Error('already armed');armed=id},release(id){if(active?.id!==id)throw Error('not held');events.push({id,step:'release',org:org()});active.go()}};
 Object.defineProperty(window,'__bitmapQA',{value:gate});
 Response.prototype.blob=async function(...args){
   const b=await Reflect.apply(orig,this,args);
   if(!armed || this.url!==location.origin+path)return b;
   const id=armed;armed=null;const digest=[...new Uint8Array(await crypto.subtle.digest('SHA-256',await b.arrayBuffer()))].map(x=>x.toString(16).padStart(2,'0')).join('');
   const barrier=new Promise(resolve=>{active={id,go:resolve}});events.push({id,step:'held',org:org(),status:this.status,digest});
   await barrier;active=null;events.push({id,step:'returned',org:org()});return b;
 };
 URL.createObjectURL=function(b){const url=create(b);if(b instanceof Blob && ['image/png','application/octet-stream'].includes(b.type))urls.push({url,type:b.type,createOrg:org(),revokes:0});return url};
 URL.revokeObjectURL=function(url){const v=urls.find(r=>r.url===url);if(v)v.revokes++;return revoke(url)};
})();
