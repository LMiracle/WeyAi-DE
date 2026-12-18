import fs from 'node:fs'
import path from 'node:path'
const dir=path.resolve(process.argv[2]);const to=path.join(dir,'de-package')
if(!fs.existsSync(path.join(dir,'dist/index.html'))||!fs.existsSync(path.join(to,'package.json')))throw Error('Missing renderer or overlay')
for(const folder of ['electron','dist','build','LICENSE'])fs.cpSync(path.join(dir,folder),path.join(to,folder),{recursive:true})
console.log('Local renderer and desktop assets staged')
