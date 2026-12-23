# Read-only RC7 checks. Run separately before installation, while open and after removal.
[CmdletBinding()]
param(
 [Parameter(Mandatory)][ValidateSet('Before','Installed','Removed','Payload')][string]$Phase,
 [string]$Installer,
 [string]$PayloadPath
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
function Require([bool]$ok,[string]$why){if(!$ok){throw $why}}
function Digest([string]$file){(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()}
if(!$Installer){$Installer=Join-Path $PSScriptRoot 'WeyAi-IM-Setup-2.0.0-rc.7.exe'}
$pin='1804123e1ae3f6c6e55400fec4d9fe24f8ef11b6b439842f0d99b2fce81edd8c'
Require ((Digest $Installer) -eq $pin) 'INSTALLER_MISMATCH'
$manifest=Join-Path $PSScriptRoot 'windows-payload.json'
Require ((Digest $manifest) -eq 'cbb2bf96113aa5f99a2d60674da025b5f254d05cbc8dbbb57cb336b44fd87f3a') 'MANIFEST_MISMATCH'
$entries=(Get-Content -Raw -LiteralPath $manifest | ConvertFrom-Json).PSObject.Properties
Require (@($entries).Count -eq 73) 'INCOMPLETE_MANIFEST'
$dir=Join-Path $env:LOCALAPPDATA 'Programs\WeyAi IM'
$report=[ordered]@{phase=$Phase;installer=$pin;utc=[datetime]::UtcNow.ToString('o')}
if($Phase -eq 'Payload'){
 Require (![string]::IsNullOrWhiteSpace($PayloadPath)) 'SPECIFY_EXTRACTED_PATH'
 $dir=(Resolve-Path -LiteralPath $PayloadPath).Path
}else{
 Require (!$PayloadPath) 'PAYLOAD_OVERRIDE_FORBIDDEN'
 $roots=@('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall','HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall','HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall')
 $apps=@(foreach($reg in $roots){if(Test-Path $reg){Get-ChildItem $reg | Where-Object {$_.GetValue('DisplayName') -like 'WeyAi IM*'}}})
 $running=@(Get-Process | Where-Object ProcessName -eq 'WeyAi IM')
 $report.registrations=$apps.Count;$report.processes=$running.Count
 $report.userProfilePresent=Test-Path -LiteralPath (Join-Path $env:APPDATA 'WeyAi-IM')
 if($Phase -eq 'Installed'){
  Require ($apps.Count -eq 1 -and $apps[0].Name.StartsWith('HKEY_CURRENT_USER\')) 'EXPECTED_ONE_USER_INSTALL'
  Require ($apps[0].GetValue('DisplayVersion') -eq '2.0.0-rc.7') 'WRONG_VERSION'
  $exe=Join-Path $dir 'WeyAi IM.exe'
  $windows=@($running | Where-Object {$_.Path -eq $exe -and $_.MainWindowHandle -ne 0})
  Require ($windows.Count -eq 1) 'EXPECTED_ONE_VISIBLE_INSTALLED_WINDOW'
  $report.windowPid=$windows[0].Id
  $report.startedUtc=$windows[0].StartTime.ToUniversalTime().ToString('o')
 }else{
  Require ($running.Count -eq 0 -and $apps.Count -eq 0 -and !(Test-Path -LiteralPath $dir)) 'EXISTING_INSTALL_OR_PROCESS'
  if($Phase -eq 'Before'){Require (!$report.userProfilePresent) 'NONEMPTY_USER_PROFILE'}
 }
}
if($Phase -in 'Payload','Installed'){
 foreach($entry in $entries){
  $f=Join-Path $dir $entry.Name
  Require ((Digest $f) -eq $entry.Value) ('PAYLOAD_MISMATCH '+$entry.Name)
 }
 $report.verifiedFiles=@($entries).Count
}
$report.result='PASS';$report | ConvertTo-Json -Compress
