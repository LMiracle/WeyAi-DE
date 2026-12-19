param([int]$OwnerPid,[string]$Sample)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$ae=[Windows.Automation.AutomationElement]
function Condition($key,$val){New-Object Windows.Automation.PropertyCondition($key,$val)}
$scope=[Windows.Automation.TreeScope]::Descendants
$proc=Condition $ae::ProcessIdProperty $OwnerPid
Add-Type @'
using System;
using System.Runtime.InteropServices;
public class PickerWindow {
 [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr hwnd,int id);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int SendMessage(IntPtr hwnd,int msg,int wp,System.Text.StringBuilder lp);
 [DllImport("user32.dll", CharSet=CharSet.Unicode,EntryPoint="SendMessageW")] public static extern int SendText(IntPtr hwnd,int msg,int wp,string lp);
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd,int msg,int wp,IntPtr lp);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr FindWindowEx(IntPtr parent,IntPtr after,string cls,string name);
 [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr hwnd,out int pid);
 [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr hwnd,int cmd);
 public static IntPtr Find(int pid){int id; IntPtr h=IntPtr.Zero;while((h=FindWindowEx(IntPtr.Zero,h,"#32770",null))!=IntPtr.Zero){GetWindowThreadProcessId(h,out id);if(id==pid)return h;IntPtr owner=GetWindow(h,4);if(owner!=IntPtr.Zero){GetWindowThreadProcessId(owner,out id);if(id==pid)return h;}}return IntPtr.Zero;}
}
'@
for($i=0;$i -lt 100;$i++){
 $handle=[PickerWindow]::Find($OwnerPid)
 if($handle -ne [IntPtr]::Zero){$dlg=$ae::FromHandle($handle)}
 if($dlg){break};Start-Sleep -Milliseconds 150
}
if(!$dlg){throw 'No native dialog for test process'}
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Start-Sleep -Milliseconds 1800
$filter=[PickerWindow]::GetDlgItem($handle,1136)
$field=[PickerWindow]::GetDlgItem($handle,1148)
$button=[PickerWindow]::GetDlgItem($handle,1)
[Console]::Error.WriteLine("picker: $($dlg.Current.Name), $filter $field $button")
if($filter -ne [IntPtr]::Zero -and $field -ne [IntPtr]::Zero -and $button -ne [IntPtr]::Zero){
 $text=New-Object Text.StringBuilder 1024
 $count=[PickerWindow]::SendMessage($filter,326,0,$null)
 $null=[PickerWindow]::SendMessage($filter,13,1024,$text)
 Write-Output "filter count $count, selected $text"
 if($count -ne 1 -or "$text" -notmatch '\*\.\*|\(\*\)|All Files|\u6240\u6709\u6587\u4ef6'){throw "Unexpected filter $count : $text"}
 $null=[PickerWindow]::SendText($field,12,0,$Sample)
 $null=[PickerWindow]::PostMessage($button,245,0,[IntPtr]::Zero)
 exit 0
}
$combos=$dlg.FindAll($scope,(Condition $ae::ControlTypeProperty ([Windows.Automation.ControlType]::ComboBox)))
$all=$false
foreach($combo in $combos){
 [Console]::Error.WriteLine('combo: '+$combo.Current.AutomationId+' '+$combo.Current.Name)
 if($combo.Current.AutomationId -eq '1136'){
  $combo.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern).Expand()
  Start-Sleep -Milliseconds 300
 }
 try{$names=$combo.GetCurrentPattern([Windows.Automation.SelectionPattern]::Pattern).Current.GetSelection()|ForEach-Object {$_.Current.Name};foreach($n in $names){if($n -match '\(\*\.\*\)|\(\*\)|All Files|\u6240\u6709\u6587\u4ef6'){Write-Output "native filter: $n";$all=$true}}}catch{}
}
if(!$all){throw "All-files filter not found: $($combos.Count)"}
$edit=$dlg.FindFirst($scope,(Condition $ae::AutomationIdProperty '1148'))
if($edit.Current.ControlType -ne [Windows.Automation.ControlType]::Edit){$edit=$edit.FindFirst($scope,(Condition $ae::ControlTypeProperty ([Windows.Automation.ControlType]::Edit)))}
$edit.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).SetValue($Sample)
$open=$dlg.FindFirst($scope,(Condition $ae::AutomationIdProperty '1'))
$open.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
