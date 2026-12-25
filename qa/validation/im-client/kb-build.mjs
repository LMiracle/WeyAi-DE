import fs from 'node:fs'
import path from 'node:path'
import {knowledge} from '../../../de-im/client/knowledge.mjs'
const root=path.resolve('dist/kb-grant-ui')
fs.mkdirSync(path.join(root,'src/desktop'),{recursive:true})
for(const key of ['TEMP','TMP','TMPDIR'])process.env[key]=root
if(!fs.existsSync(path.join(root,'node_modules')))fs.symlinkSync(path.resolve('dist/v200/pc/node_modules'),path.join(root,'node_modules'),'junction')
await knowledge(root)
console.log('PASS locked KB renderer + Host build')
