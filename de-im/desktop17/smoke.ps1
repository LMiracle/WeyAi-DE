param([ValidateSet('desktop17','desktop17-auth')][string]$OutputName='desktop17')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$out=[IO.Path]::GetFullPath("$PSScriptRoot\..\..\dist\$OutputName")
$env:TEMP=$env:TMP=$out
$test="$out\test\app"
New-Item -ItemType Directory -Path $test -Force | Out-Null
Copy-Item "$out\DE-IM-CLIENT\*" $test -Force
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /platform:x64 /out:$test\Smoke.exe /r:$test\DE-IM-CLIENT.exe /r:$test\Microsoft.Web.WebView2.Core.dll /r:$test\Microsoft.Web.WebView2.WinForms.dll Smoke.cs
if($LASTEXITCODE){throw 'compile smoke'}
Set-Location $test
& .\Smoke.exe | Tee-Object "$out\smoke.log"
if($LASTEXITCODE){throw 'smoke failed'}
