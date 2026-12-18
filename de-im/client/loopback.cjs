// The browser returns only an authorization code. The broker keeps the PKCE verifier.
const http=require('node:http')
const {timingSafeEqual}=require('node:crypto')
const host='127.0.0.1',port=18672
async function listen(){
  let state='',finish=null,consumed=false
  const server=http.createServer({maxHeaderSize:8192,requestTimeout:8000,headersTimeout:6000},async(req,res)=>{
    function answer(status,text){
      res.writeHead(status,{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'",Connection:'close'})
      res.end(text)
    }
    if(req.method!=='GET'||req.headers.host!==host+':'+port||!req.url.startsWith('/sso/desktop?')||req.url.length>4096||!finish||consumed)return answer(400,'请求无效或已过期')
    const query=req.url.slice(req.url.indexOf('?')+1),q=new URLSearchParams(query)
    const value=q.get('state')||''
    if(!/^[a-zA-Z0-9_-]{43}$/.test(value)||!timingSafeEqual(Buffer.from(value),Buffer.from(state))||q.getAll('state').length!==1||
       q.getAll('code').length+q.getAll('error').length!==1||!(q.get('code')||q.get('error')))return answer(400,'授权参数无效')
    consumed=true
    try{await finish(query);answer(200,'授权成功，请返回微元数字员工客户端。')}
    catch{answer(400,'授权未完成，请返回客户端查看原因。')}
    finally{close()}
  })
  server.maxConnections=8;server.setTimeout(20000)
  const close=()=>{consumed=true;finish=null;clearTimeout(timer);server.close();server.closeIdleConnections()}
  let timer
  await new Promise((resolve,reject)=>{
    server.once('error',err=>reject(Error(err.code==='EADDRINUSE'?'CALLBACK_BUSY':'CALLBACK_UNAVAILABLE')))
    server.listen({host,port,exclusive:true},resolve)
  })
  timer=setTimeout(close,300000);timer.unref()
  return {close,arm(expected,callback){if(consumed||finish||!/^[a-zA-Z0-9_-]{43}$/.test(expected))throw Error('INVALID_FLOW');state=expected;finish=callback}}
}
module.exports={listen}
