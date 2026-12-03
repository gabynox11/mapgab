# Voix française féminine pour les annonces de MapGab (Hortense / Julie de Windows). Lancé en administrateur par MapGab.
$ErrorActionPreference = "Continue"
Add-Type -AssemblyName System.Speech
function VoixFemmeFr {
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'fr*' -and $_.VoiceInfo.Gender -eq 'Female' } |
       Select-Object -First 1
  $s.Dispose()
  if ($v) { return $v.VoiceInfo.Name } else { return $null }
}
$nom = VoixFemmeFr
if ($nom) { Write-Output "ok:$nom"; exit 0 }
# 1) pack de synthèse vocale français de Windows (gratuit, téléchargé par Windows Update)
$cap = Get-WindowsCapability -Online -Name "Language.TextToSpeech~~~fr-FR*" -ErrorAction SilentlyContinue
if ($cap -and $cap.State -ne "Installed") { Add-WindowsCapability -Online -Name $cap.Name | Out-Null }
# 2) rendre les voix « OneCore » (Julie, Hortense) visibles par l'interface vocale utilisée par MapGab
$src = "HKLM:\SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens"
foreach ($dst in @("HKLM:\SOFTWARE\Microsoft\Speech\Voices\Tokens", "HKLM:\SOFTWARE\WOW6432Node\Microsoft\SPEECH\Voices\Tokens")) {
  if (-not (Test-Path $dst)) { continue }
  Get-ChildItem $src -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match "frFR_(Julie|Hortense)" } | ForEach-Object {
    $cible = Join-Path $dst $_.PSChildName
    if (-not (Test-Path $cible)) { Copy-Item -Path $_.PSPath -Destination $dst -Recurse -Force }
  }
}
$nom = VoixFemmeFr
if ($nom) { Write-Output "ok:$nom" } else { Write-Output "absente" }
