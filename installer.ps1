# Installation de MapGab : gratuite, 100 % locale, moins de 10 Go
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
trap { Write-Host "`nErreur : $($_.Exception.Message)" -ForegroundColor Red; Read-Host "Appuie sur Entrée pour fermer"; exit 1 }
Set-Location $PSScriptRoot
function Etape($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }

Etape "Vérification de l'espace disque"
$lettre = (Get-Item $PSScriptRoot).PSDrive.Name
$libre = [math]::Round((Get-PSDrive $lettre).Free / 1GB, 1)
Write-Host "Espace libre sur ${lettre}: $libre Go (nécessaire : ~6 Go)"
if ($libre -lt 7) { Write-Host "Espace insuffisant : libère au moins 7 Go puis relance." -ForegroundColor Red; Read-Host "Appuie sur Entrée pour fermer"; exit 1 }

Etape "Python"
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py -or (& python --version 2>&1) -notmatch "3\.(1[0-9])") {
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path","User") + ";" + [Environment]::GetEnvironmentVariable("Path","Machine")
}
python --version

Etape "Environnement Python et bibliothèques (~0,6 Go)"
if (-not (Test-Path ".venv")) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip --no-cache-dir -q
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt --no-cache-dir -q
# ancienne interface (anciennes installations seulement) : libère ~400 Mo ; absent chez un nouvel utilisateur
$ErrorActionPreference = "Continue"
& .\.venv\Scripts\python.exe -m pip uninstall -y -q gradio gradio_client pandas *> $null
$ErrorActionPreference = "Stop"

Etape "Ollama (moteur d'IA local)"
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path","User") + ";" + [Environment]::GetEnvironmentVariable("Path","Machine")
}
if (-not (Get-Process ollama -ErrorAction SilentlyContinue)) { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep 4 }

Etape "Modèle qwen3:4b (~2,5 Go)"
ollama pull qwen3:4b

Etape "Raccourci sur le bureau"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\MapGab.lnk")
$s.TargetPath = "$PSScriptRoot\lancer.bat"; $s.WorkingDirectory = $PSScriptRoot; $s.Save()

$taille = [math]::Round(((Get-ChildItem .venv -Recurse -File | Measure-Object Length -Sum).Sum) / 1GB, 2)
Write-Host "`nInstallation terminée. Environnement Python : $taille Go. Lance MapGab depuis le raccourci du bureau." -ForegroundColor Green
Read-Host "Appuie sur Entrée pour fermer"
