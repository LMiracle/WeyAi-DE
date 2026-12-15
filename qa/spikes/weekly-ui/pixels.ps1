$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime];[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime];[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime];[void][Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'} | Select-Object -First 1
function Await($op,$t){$task=$method.MakeGenericMethod($t).Invoke($null,@($op));$task.Wait();return $task.Result}
$root=(Resolve-Path (Join-Path $PSScriptRoot '../../evidence/t04-weekly-ui-20261208-122824')).Path
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('zh-Hans-CN'))
$output=@();foreach($role in 'requester','manager'){
  $file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Join-Path $root ($role+'.png')))) ([Windows.Storage.StorageFile]);$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);$dec=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);$bm=Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);$result=Await ($engine.RecognizeAsync($bm)) ([Windows.Media.Ocr.OcrResult]);$text=$result.Text -replace '\s','';$stream.Dispose();$bm.Dispose()
  # Print only aggregate matches; keep manager-only text inside this local process.
  $sql=Get-Content (Join-Path $root 'fixture-sql.json') -Raw -Encoding UTF8 | ConvertFrom-Json;$hits=@();foreach($row in $sql.views.$role.rows){if($row.text){$s=$row.text -replace '[\s\p{P}]','';$s=$s.Substring(0,[Math]::Min(5,$s.Length));$hits+= [regex]::Matches(($text -replace '[\s\p{P}]',''),[regex]::Escape($s)).Count}}
  $nums=@();if($role -eq 'requester'){foreach($n in '230','30','200','150','20','130','80','10','70'){if($text.Contains($n)){$nums+=$n}}}
  $output+= [ordered]@{role=$role;file=($role+'.png');engine='Windows.Media.Ocr (on-device)';lineCount=@($result.Lines | ForEach-Object { $_ }).Length;publicBodyPrefixHits=$hits;publicNumbersRecognized=$nums}
};ConvertTo-Json -Depth 5 -InputObject $output
