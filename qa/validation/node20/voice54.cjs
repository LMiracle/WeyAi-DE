// Run from transformed DE desktop sources. Exercise the actual WorkBadge and pacing code in Chrome.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const root=path.resolve(process.argv[2]),esbuild=require(path.join(root,'node_modules/esbuild'))
const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright')
const js=esbuild.buildSync({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import {WorkBadge,chatDelay,deWorkEvent} from './src/deWork';
const msg={id:'qa',conversationId:'qa-dm'};createRoot(document.getElementById('root')).render(<WorkBadge message={msg}/>);
window.report=state=>deWorkEvent({origin:'qa',conversationId:'qa-dm',state});
window.delay=chatDelay;`,loader:'tsx',resolveDir:root},bundle:true,write:false,jsx:'automatic',platform:'browser'}).outputFiles[0].text
;(async()=>{const browser=await chromium.launch({channel:'chrome'});try{
 const page=await browser.newPage();await page.setContent('<div id="root"></div>');await page.addScriptTag({content:js})
 await page.evaluate(()=>window.report('running'));await page.getByText('收到，我看一下。').waitFor();await page.getByText('正在处理，稍等一下。').waitFor({timeout:6000});
 await page.getByText(/还在处理中，已用/).waitFor({timeout:24000});await page.evaluate(()=>window.report('completed'));await page.getByText('已回复').waitFor()
 const delays=await page.evaluate(()=>{let list=['一句','稍长一点的第二句','三'].map(body=>({body,authorId:'e',quotedMessageId:'root'}));return [0,1,2].map(i=>window.delay(list,i,true)).concat(window.delay(list,2,false))})
 assert(delays[0]===0&&delays[1]>0&&delays[2]>delays[1]&&delays[3]===0);console.log('PASS actual React badge running, processing, elapsed, done; sequence delays ms',delays)
}finally{await browser.close()}})().catch(e=>{console.error(e.message);process.exitCode=1})
