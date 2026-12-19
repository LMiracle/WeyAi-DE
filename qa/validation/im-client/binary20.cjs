// Real Cumora composer and attachment card; isolated browser, fixture member API.
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs')
const dir=path.resolve(process.argv[2]),{chromium}=require(process.env.DE_PLAYWRIGHT||'../../../../monkey-ai/web/node_modules/playwright')
async function run(){
 const {decodeUpload}=await import('../../../de-im/enterprise16/attachments.mjs')
 const built=await require(path.join(dir,'node_modules/esbuild')).build({absWorkingDir:dir,bundle:true,write:false,jsx:'automatic',alias:{'@':path.join(dir,'src')},define:{'import.meta.env':'{}'},plugins:[{name:'card',setup(b){b.onLoad({filter:/[\\/]components[\\/]Message\.tsx$/},a=>({loader:'tsx',contents:fs.readFileSync(a.path,'utf8')+'\nexport {AttachmentCard}'}))}}],stdin:{resolveDir:dir,loader:'tsx',contents:`import {createRoot} from 'react-dom/client';import {Composer} from './src/desktop/ChatPane';import {AttachmentCard} from './src/components/Message';import {useAuth} from './src/stores/auth';useAuth.setState({token:'fixture',activeCompanyId:'t',readOnly:false,user:{id:'u'}});const root=createRoot(document.body);window.paint=(a)=>root.render(<><Composer convoId="one" typingNames={[]}/>{a&&<AttachmentCard key={a.name} msg={{conversationId:'one',id:'saved',attachments:[a]}}/>}</>);window.paint()`}})
 const browser=await chromium.launch({channel:'chrome'});try{
 const p=await browser.newPage();p.setDefaultTimeout(90000);p.on('pageerror',console.error)
 const posts=[],chunks=[],gets=[],uploadId='ab'.repeat(16);let file,expected
 await p.route('**/*',r=>{const req=r.request(),u=new URL(req.url());assert.equal(u.origin,'https://im.test');if(u.pathname==='/')return r.fulfill({contentType:'text/html',body:'<body></body>'})
 assert.equal(req.headers().authorization,'Bearer fixture');assert.equal(req.headers()['x-company-id'],'t')
 if(u.pathname==='/api/conversations/one/messages'&&req.method()==='POST'){posts.push(req.postDataJSON());return r.fulfill({json:{id:'saved',sequence:posts.length}})}
 if(u.pathname==='/api/conversations/one/uploads'){assert.equal(req.method(),'POST');assert.deepEqual(req.postDataJSON(),{name:'large.xyz',size:expected.length});return r.fulfill({json:{uploadId}})}
 if(u.pathname==='/api/conversations/one/uploads/'+uploadId){assert.equal(req.method(),'POST');const {offset,dataBase64}=req.postDataJSON(),bytes=Buffer.from(dataBase64,'base64');assert.equal(offset,chunks.length*1048576);assert(bytes.equals(expected.subarray(offset,offset+1048576)));chunks.push(bytes);return r.fulfill({json:{offset:offset+bytes.length}})}
 if(u.pathname==='/api/conversations/one/messages/saved/files/0'&&req.method()==='GET'){
   if(file.uploadId){assert.equal(u.search,'?offset='+gets.length*1048576);const data=chunks[gets.length].toString('base64');gets.push(u.search);return r.fulfill({json:{name:file.name,data}})}
   assert.equal(u.search,'');return r.fulfill({json:{name:file.name,data:file.dataBase64}})
 }
 return r.abort()})
 await p.goto('https://im.test');await p.addScriptTag({content:built.outputFiles[0].text})
 const picker=p.locator('input[type=file]');assert.equal(await picker.getAttribute('accept'),null)
 async function pick(name,buffer){const event=p.waitForEvent('filechooser');await p.locator('input[type=file] + button').click();const chooser=await event;assert(!chooser.isMultiple());await chooser.setFiles({name,buffer,mimeType:'application/octet-stream'})}
 const dialog=p.waitForEvent('dialog').then(async d=>{assert.match(d.message(),/非空/);await d.dismiss()});await pick('invalid.bin',Buffer.alloc(0));await dialog;assert.equal(posts.length,0)
 for(const name of ['报表.xlsx','book.xls','word.docx','word.doc','talk.pptx','talk.ppt','paper.pdf','unknown','binary.txt','note.md']){
 const text=name==='note.md',buffer=text?Buffer.from('<img src=x>中文'):name==='unknown'?Buffer.alloc(5242880,255):Buffer.from([80,75,3,4,0,255,128]);const before=posts.length
 await pick(name,buffer);const editor=p.locator('.rich-input[contenteditable=true]');await editor.fill('check');await p.getByRole('listitem').filter({hasText:name}).filter({hasText:'application/octet-stream'}).waitFor();const posted=p.waitForResponse(r=>r.request().method()==='POST');await editor.press('Enter');await posted
 assert.equal(posts.length,before+1);file=posts.at(-1).file;assert.equal(file.name,name);assert.equal(file.dataBase64,buffer.toString('base64'));assert.equal(posts.at(-1).body,'check')
 const {mime,bytes}=decodeUpload(file);assert(bytes.equals(buffer));assert.equal(mime,text?'text/plain':'application/octet-stream');await p.evaluate(a=>window.paint(a),{name,mime,size:buffer.length,kind:'file'})
 const save=p.getByRole('button',{name:'下载 · '+name,exact:true});await save.waitFor();const preview=p.getByRole('button',{name:'预览',exact:true});assert.equal(await preview.count(),Number(text))
 if(text){await preview.click();await p.getByText('<img src=x>中文',{exact:true}).waitFor();assert.equal(await p.locator('pre img').count(),0)}
 const download=p.waitForEvent('download');await save.click();const d=await download;assert.equal(d.suggestedFilename(),name);assert(fs.readFileSync(await d.path()).equals(buffer));console.log('PASS',name,buffer.length,Object.keys(file))
 }
 expected=require('node:crypto').randomBytes(5242881)
 const before=posts.length,editor=p.locator('.rich-input[contenteditable=true]');await editor.fill('large')
 await pick('large.xyz',expected);await p.getByText(/上传中 \d+%/).waitFor();await p.getByText(/上传中 \d+%/).waitFor({state:'hidden'});assert.equal(posts.length,before);assert(Buffer.concat(chunks).equals(expected))
 const posted=p.waitForResponse(r=>r.url().endsWith('/messages')&&r.request().method()==='POST');await editor.press('Enter');await posted;file=posts.at(-1).file;assert.deepEqual(file,{name:'large.xyz',uploadId})
 await p.evaluate(a=>window.paint(a),{name:file.name,mime:'application/octet-stream',size:expected.length,kind:'file'})
 const download=p.waitForEvent('download');await p.getByRole('button',{name:'下载 · large.xyz'}).click();assert(fs.readFileSync(await (await download).path()).equals(expected));assert.equal(gets.length,chunks.length);console.log('PASS large picker, progress, explicit send, upload/download',gets.length)
 file={name:'wrong.txt',dataBase64:Buffer.from([0,255]).toString('base64')}
 await p.evaluate(a=>window.paint(a),{name:file.name,mime:'text/plain',size:2,kind:'file'})
 await p.getByRole('button',{name:'下载 · wrong.txt'}).waitFor();await p.getByRole('button',{name:'预览',exact:true}).click();await p.getByText(/不支持文本预览/).waitFor();assert.equal(await p.locator('pre').count(),0);console.log('PASS invalid UTF-8/NUL text preview blocked')
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
