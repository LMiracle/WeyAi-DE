param([Parameter(Mandatory)][string]$Source,[string]$Origin='http://127.0.0.1:18772',[switch]$Prepared)
$ErrorActionPreference='Stop'
$src=(Resolve-Path $Source).Path
$lock=Get-Content "$PSScriptRoot/../upstream.lock.json" -Raw|ConvertFrom-Json
function Gate($Step){if($LASTEXITCODE -ne 0){throw "$Step failed: $LASTEXITCODE"}}
if((git -C $src rev-parse HEAD) -ne $lock.commit -or (Get-FileHash "$src/package-lock.json").Hash -ne $lock.packageLockSha256){throw 'Wrong upstream: export with core.autocrlf=false'}
if($Origin -notmatch '^http://127\.0\.0\.1:\d+$|^https://[a-z0-9.-]+(:\d+)?$'){throw 'Invalid origin'}
Push-Location $src
try{
 if(!$Prepared){
   if(git status --porcelain){throw 'Fresh export required'}
   npm.cmd ci --ignore-scripts --no-audit --no-fund;Gate 'dependencies'
   node "$PSScriptRoot/desktop.mjs" $src $Origin;Gate 'desktop'
   py -3 -IB "$PSScriptRoot/brand.py" $src;Gate 'branding'
 }
 node "$PSScriptRoot/renderer.mjs" $src;Gate 'renderer'
 $env:VITE_CUMORA_API_BASE=$Origin
 $env:CSC_IDENTITY_AUTO_DISCOVERY='false'
 node node_modules/typescript/bin/tsc -b;Gate 'typescript'
 node node_modules/vite/bin/vite.js build;Gate 'web'
 node "$PSScriptRoot/stage.mjs" $src;Gate 'stage'
 $cache=Join-Path (Split-Path $src) 'electron-33'
 $options=@('--win','--x64','--publish','never','-c.win.signAndEditExecutable=false')
 $metadata=Get-Content 'de-package/package.json' -Raw -Encoding UTF8|ConvertFrom-Json
 if($metadata.name -ne 'weyai-im' -or $metadata.version -notmatch '^2\.0\.0-alpha\.[0-9]+$'){throw 'Expected internal alpha package; not a signing or production entry point'}
 if(Test-Path "$cache/electron.exe"){
   if((Get-FileHash "$cache/electron.exe").Hash -ne '1925f358e7f0e9675a5ac4198fb076613f0db318da56d388799a97be74a5b19c'){throw 'Electron artifact drift'}
   $options+="-c.electronDist=$cache"
 }
 node node_modules/electron-builder/cli.js @options;Gate 'Windows package'
 Get-FileHash release/*.exe
}finally{Pop-Location}
