param([int]$NativePid)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$u=[System.Windows.Automation.AutomationElement]
$ts=[System.Windows.Automation.TreeScope]
$any=[System.Windows.Automation.Condition]::TrueCondition
function targets($regex){
 foreach($top in $u::RootElement.FindAll($ts::Children,$any)){
  if($top.Current.ClassName -notmatch '^(Shell_TrayWnd|TopLevelWindowForOverflowXamlIsland|NotifyIconOverflowWindow)$'){continue}
  foreach($item in $top.FindAll($ts::Descendants,$any)){
   if($item.Current.Name.Trim() -match $regex -and !$item.Current.IsOffscreen -and $item.Current.IsEnabled){$item}
  }
 }
}
function invokeUnique($items){
 if($items.Count -ne 1){throw "not unique: $($items.Count)"}
 $pattern=$null
 if(!$items[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$pattern)){throw 'no invoke pattern'}
 $pattern.Invoke()
}
$proc=Get-Process -Id $NativePid
if($proc.ProcessName -ne 'WeyAi IM' -or $proc.MainWindowHandle -ne 0){throw 'expected hidden IM'}
if(@(Get-Process -Name 'WeyAi IM'|Where-Object { $_.Id -ne $NativePid -and $_.MainWindowHandle -ne 0 }).Count){throw 'other client'}
$found=@(targets '^WeyAi IM$')
if(!$found.Count){
 invokeUnique @(targets '^(\u663e\u793a\u9690\u85cf\u7684\u56fe\u6807|Show hidden icons)$')
 Start-Sleep -Milliseconds 600
 $found=@(targets '^WeyAi IM$')
}
if($proc.HasExited){throw 'process ended'}
if(!$found.Count){
 foreach($top in $u::RootElement.FindAll($ts::Children,$any)){
  if($top.Current.ClassName -match 'Overflow|TrayWnd'){Write-Host $top.Current.ClassName
   foreach($item in $top.FindAll($ts::Descendants,$any)){if($item.Current.Name -match 'WeyAi'){Write-Host $item.Current.Name $item.Current.IsOffscreen $item.Current.ClassName}}
  }
 }
}
invokeUnique $found
Start-Sleep -Milliseconds 800
$proc.Refresh()
if($proc.MainWindowHandle -eq 0){throw 'window not restored'}
Write-Host "PASS shell tray restore PID $NativePid HWND $($proc.MainWindowHandle)"
