# Crée une version PORTABLE de MapGab (clé USB ou disque externe) : rien à installer sur l'ordinateur qui l'utilise.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
trap { Write-Host "`nErreur : $($_.Exception.Message)" -ForegroundColor Red; Read-Host "Appuie sur Entrée pour fermer"; exit 1 }
Set-Location $PSScriptRoot
function Etape($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }
function TailleGo($p) { if (Test-Path $p) { [math]::Round(((Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum) / 1GB, 2) } else { 0 } }
function Copier($src, $dst, $exclDossiers = @(), $exclFichiers = @()) {
    $a = @($src, $dst, "/E", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/XD", "__pycache__") + $exclDossiers
    if ($exclFichiers.Count) { $a += @("/XF") + $exclFichiers }
    & robocopy @a | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copie impossible : $src" }
}

Etape "MapGab doit être fermé"
$mg = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "mapgab\.lanceur" }
if ($mg) {
    $r = Read-Host "MapGab est ouvert. Le fermer maintenant pour copier sa base proprement ? (O/N)"
    if ($r -notmatch "^[oOyY]") { throw "ferme MapGab puis relance ce script" }
    $mg | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep 3
}

Etape "Choix de la clé USB"
$vols = @(Get-Volume | Where-Object { $_.DriveLetter -and $_.DriveType -eq "Removable" })
if ($vols.Count) {
    $vols | ForEach-Object { Write-Host ("  {0}:  {1}  ({2} Go libres sur {3} Go, {4})" -f $_.DriveLetter, $_.FileSystemLabel, [math]::Round($_.SizeRemaining/1GB,1), [math]::Round($_.Size/1GB,1), $_.FileSystem) }
} else { Write-Host "  Aucune clé USB détectée (un disque externe convient aussi)." }
$lettre = (Read-Host "Lettre du lecteur de destination (ex. E)").Trim().TrimEnd(":").ToUpper()
if (-not (Test-Path "${lettre}:\")) { throw "lecteur ${lettre}: introuvable" }
if ("${lettre}:" -eq (Get-Item $PSScriptRoot).PSDrive.Name + ":") { throw "choisis un autre lecteur que celui de MapGab" }
$dest = "${lettre}:\MapGab"

$avecIA = $false
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
$modeles = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { "$env:USERPROFILE\.ollama\models" }
if ($ollama) {
    $tIA = (TailleGo (Split-Path $ollama.Source)) + (TailleGo $modeles)
    $r = Read-Host "Inclure l'assistant IA (Ollama + modèle, environ $tIA Go) ? (O/N)"
    $avecIA = $r -match "^[oOyY]"
}
$besoin = (TailleGo ".venv\Lib\site-packages") + (TailleGo "bibliotheque") + (TailleGo "fichiers") + 0.1
if ($avecIA) { $besoin += $tIA }
$libre = [math]::Round((Get-PSDrive $lettre).Free / 1GB, 1)
Write-Host "Place nécessaire : environ $([math]::Round($besoin,1)) Go — libre sur ${lettre}: $libre Go"
if ($libre -lt $besoin) { throw "pas assez de place sur ${lettre}:" }
$fs = (Get-Volume -DriveLetter $lettre).FileSystem
if ($fs -eq "FAT32") { Write-Host "Attention : clé en FAT32 (fichiers limités à 4 Go). exFAT ou NTFS conseillé." -ForegroundColor Yellow }

Etape "Python portable"
$py = ".venv\Scripts\python.exe"
$ver = (& $py -c "import sys;print('%d.%d.%d'%sys.version_info[:3])").Trim()
$mm = (& $py -c "import sys;print('%d%d'%sys.version_info[:2])").Trim()
Write-Host "Version de Python de MapGab : $ver"
New-Item -ItemType Directory -Force "$dest\python" | Out-Null
$zip = "$env:TEMP\python-$ver-embed-amd64.zip"
if (-not (Test-Path $zip)) {
    $url = "https://www.python.org/ftp/python/$ver/python-$ver-embed-amd64.zip"
    Write-Host "Téléchargement de $url"
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
}
Expand-Archive $zip -DestinationPath "$dest\python" -Force
# chemins de Python : sa bibliothèque standard, ses paquets, et le dossier de MapGab (un niveau au-dessus)
Set-Content "$dest\python\python$mm._pth" -Encoding ASCII -Value @("python$mm.zip", ".", "Lib\site-packages", "..", "import site")

Etape "Bibliothèques Python (copie de celles de MapGab)"
Copier ".venv\Lib\site-packages" "$dest\python\Lib\site-packages"

Etape "Application MapGab"
Copier "mapgab" "$dest\mapgab" @() @("*.msi")
foreach ($f in @("requirements.txt", "LISEZMOI.txt")) { if (Test-Path $f) { Copy-Item $f $dest -Force } }
if (Test-Path "connaissances") { Copier "connaissances" "$dest\connaissances" }
Copier "fichiers" "$dest\fichiers"

Etape "Base d'apprentissage (bibliothèque)"
Copier "bibliotheque" "$dest\bibliotheque" @("debug", "ols", "winols_vm", "bibliotheque\drivers ecm\DRT", "bibliotheque\drivers ecm\ORI", "bibliotheque\drivers ecm\MIX", "DRT", "ORI", "MIX") @("session.json", "vms_detectees.json")

if ($avecIA) {
    Etape "Assistant IA (Ollama + modèle)"
    Copier (Split-Path $ollama.Source) "$dest\ollama"
    Copier $modeles "$dest\ollama\models"
}

Etape "Lanceur portable"
Set-Content "$dest\PORTABLE" -Value "MapGab portable : rien n'est installé sur l'ordinateur hôte." -Encoding UTF8
$bat = @'
@echo off
chcp 65001 >nul
title MapGab portable
cd /d "%~dp0"
if exist "%~dp0ollama\ollama.exe" (
  tasklist /FI "IMAGENAME eq ollama.exe" | find /I "ollama.exe" >nul
  if errorlevel 1 (
    set "OLLAMA_MODELS=%~dp0ollama\models"
    start "" /B "%~dp0ollama\ollama.exe" serve
  )
)
:boucle
start "" /wait "%~dp0python\pythonw.exe" -m mapgab.lanceur
if %errorlevel%==3 goto boucle
'@
Set-Content "$dest\MapGab.bat" -Value $bat -Encoding ASCII
@"
MapGab PORTABLE
===============
Lancer : double-clic sur MapGab.bat (aucune installation, aucun droit administrateur nécessaire).

Fonctionne sur tout PC Windows 10 ou 11 en 64 bits.
- La fenêtre utilise Microsoft Edge WebView2 (présent sur Windows 10/11) ; sinon MapGab s'ouvre dans le navigateur.
- L'assistant IA n'est disponible que si le dossier « ollama » est présent sur la clé.
- Désactivé en version portable : pilotage de WinOLS et d'ECM Titanium (VM), installation de voix
  et de Tesseract, sauvegarde de VM. Tout le reste (ouverture, cartes, stages, bibliothèque, diag) fonctionne.
- Les dossiers de la bibliothèque (F:\...) n'existent que sur le PC d'origine : ce qui a déjà été appris
  est dans la base de la clé et reste utilisable partout.
"@ | Set-Content "$dest\LISEZMOI_PORTABLE.txt" -Encoding UTF8

Etape "Vérification"
$v = & "$dest\python\python.exe" -c "import sys; sys.path.insert(0, r'$dest'); import numpy, fastapi, uvicorn, mapgab, mapgab.serveur; print('ok', mapgab.PORTABLE)" 2>&1
Write-Host $v
if ($v -notmatch "ok True") { throw "la version portable ne démarre pas : $v" }

Write-Host "`nMapGab portable prêt : ${dest}  ($(TailleGo $dest) Go)" -ForegroundColor Green
Write-Host "Sur n'importe quel PC : ouvre la clé puis double-clique sur MapGab.bat"
Read-Host "Appuie sur Entrée pour fermer"
