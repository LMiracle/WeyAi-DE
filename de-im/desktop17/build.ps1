param([ValidateSet('desktop17','desktop17-auth')][string]$OutputName='desktop17')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$out=[IO.Path]::GetFullPath("$PSScriptRoot\..\..\dist\$OutputName")
$app="$out\DE-IM-CLIENT"
$sdk="$HOME\.nuget\packages\microsoft.web.webview2\1.0.3179.45"
$csc="$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
New-Item -ItemType Directory -Force $app | Out-Null
$env:TEMP=$env:TMP=$out
& $csc /nologo /codepage:65001 /out:$out\Checks.exe Checks.cs Policy.cs
if($LASTEXITCODE){throw 'checks compile'}
& "$out\Checks.exe"
if($LASTEXITCODE){throw "policy $LASTEXITCODE"}
Copy-Item "$sdk\lib\net462\Microsoft.Web.WebView2.Core.dll","$sdk\lib\net462\Microsoft.Web.WebView2.WinForms.dll","$sdk\runtimes\win-x64\native\WebView2Loader.dll","$sdk\LICENSE.txt","$sdk\NOTICE.txt" $app
& $csc /nologo /codepage:65001 /target:winexe /optimize+ /platform:x64 /out:$app\DE-IM-CLIENT.exe /r:$app\Microsoft.Web.WebView2.Core.dll /r:$app\Microsoft.Web.WebView2.WinForms.dll Policy.cs Client.cs
if($LASTEXITCODE){throw 'client compile'}
Compress-Archive -Force -Path $app -DestinationPath "$out\DE-IM-CLIENT-win-x64.zip"
Get-FileHash "$app\DE-IM-CLIENT.exe","$out\DE-IM-CLIENT-win-x64.zip" | Format-List
