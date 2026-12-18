// Run from DE root against the actual transformed renderer, without loading any user profile.
import assert from 'node:assert/strict'
import {pathToFileURL} from 'node:url'
import path from 'node:path'
const file=pathToFileURL(path.resolve(process.argv[2],'src/stores/composerDraftsStorage.ts')).href
const store=new Map()
Object.defineProperty(globalThis,'localStorage',{value:{getItem:k=>store.get(k)??null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)},configurable:true})
const mod=await import(file)
assert.deepEqual(Object.keys(mod.loadComposerDrafts()),[])
const room='direct-qa';const save=text=>mod.saveComposerDrafts({[room]:{text,attachments:[{name:'never.txt',url:'data:text/plain;base64,SEVMTE8=',kind:'file'}]}})
mod.bindDraftStorage('org','alice');save('草稿一')
assert.equal(mod.bindDraftStorage('org','bob')[room],undefined);save('草稿二')
assert.equal(mod.bindDraftStorage('other','alice')[room],undefined)
assert.equal(mod.bindDraftStorage('org','alice')[room].text,'草稿一')
assert.equal(mod.bindDraftStorage('org','bob')[room].text,'草稿二')
assert(![...store.values()].join('').includes('SEVMTE8='));assert.equal(store.size,2)
console.log('PASS draft identity separation, flush, no attachment persistence')
