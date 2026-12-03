# OCR d'une image avec le moteur intégré à Windows 10/11. Usage : ocr.ps1 image.bmp sortie.json
param([string]$img, [string]$out)
$ErrorActionPreference = "Stop"
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
  $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($img)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $sb = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  if ($null -eq $eng) { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language "en-US")) }
  if ($null -eq $eng) { throw "aucune langue OCR installee dans Windows" }
  $res = Await ($eng.RecognizeAsync($sb)) ([Windows.Media.Ocr.OcrResult])
  $lignes = @(foreach ($l in $res.Lines) {
      $mot = @($l.Words)[0]
      $r = $mot.BoundingRect
      $ms = @(foreach ($w in @($l.Words)) { ,@([int]$w.BoundingRect.X, [string]$w.Text) })
      [pscustomobject]@{ t = $l.Text; x = [int]$r.X; y = [int]($r.Y + $r.Height / 2); m = $ms } })
  $stream.Dispose()
  [IO.File]::WriteAllText($out, (ConvertTo-Json -InputObject $lignes -Compress -Depth 6), [Text.Encoding]::UTF8)
} catch {
  [IO.File]::WriteAllText($out + ".err", ($_ | Out-String), [Text.Encoding]::UTF8)
  exit 2
}
