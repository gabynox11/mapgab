# Étape 2 (une seule fois, sur le Windows du disque externe) : installe VMware, Python, Ollama et MapGab.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
trap { Write-Host "`nErreur : $($_.Exception.Message)" -ForegroundColor Red; Read-Host "Appuie sur Entrée pour fermer"; exit 1 }
$mg = Split-Path $PSScriptRoot
function Etape($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }

Etape "VMware"
$vmrun = "C:\Program Files (x86)\VMware\VMware Workstation\vmrun.exe"
if (-not (Test-Path $vmrun)) {
    $setup = Get-ChildItem "$PSScriptRoot\installateurs" -Filter "*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $setup) { throw "mets l'installateur VMware (.exe) dans $PSScriptRoot\installateurs puis relance" }
    Write-Host "Installation de $($setup.Name)…"
    Start-Process $setup.FullName -ArgumentList '/s /v"/qn EULAS_AGREED=1 AUTOSOFTWAREUPDATE=0 DATACOLLECTION=0 REBOOT=ReallySuppress"' -Wait
    if (-not (Test-Path $vmrun)) { Write-Host "Installation silencieuse refusée : l'installateur va s'ouvrir, suis-le." -ForegroundColor Yellow; Start-Process $setup.FullName -Wait }
}
# VM connues de VMware (raccourcis et détection par MapGab)
$pref = "$env:APPDATA\VMware\preferences.ini"
New-Item -ItemType Directory -Force (Split-Path $pref) | Out-Null
$i = 0; $lignes = @()
Get-ChildItem "$mg\VM" -Recurse -Filter *.vmx -ErrorAction SilentlyContinue | ForEach-Object {
    $lignes += "pref.mruVM$i.filename = `"$($_.FullName)`"", "pref.mruVM$i.displayName = `"$($_.BaseName)`""; $i++ }
if ($lignes) { Add-Content $pref $lignes -Encoding UTF8 }

Etape "Modèles d'IA"
if (Test-Path "$PSScriptRoot\ollama_models") {
    & robocopy "$PSScriptRoot\ollama_models" "$env:USERPROFILE\.ollama\models" /E /MOVE /NFL /NDL /NJH /NJS | Out-Null }

Etape "Python, bibliothèques, Ollama (installateur de MapGab)"
& powershell -NoProfile -ExecutionPolicy Bypass -File "$mg\installer.ps1"

Write-Host "`nPoste prêt. Lance MapGab avec le raccourci du bureau." -ForegroundColor Green
Write-Host "Au premier démarrage d'une VM, VMware demande si elle a été déplacée ou copiée : réponds « Je l'ai déplacée »."
Read-Host "Appuie sur Entrée pour fermer"
