# Étape 1 (sur ce PC) : copie MapGab, ses VM, l'IA et les installateurs sur le disque externe Windows.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
trap { Write-Host "`nErreur : $($_.Exception.Message)" -ForegroundColor Red; Read-Host "Appuie sur Entrée pour fermer"; exit 1 }
$src = Split-Path $PSScriptRoot
function Etape($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }
function TailleGo($p) { if (Test-Path $p) { [math]::Round(((Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum) / 1GB, 1) } else { 0 } }
function Copier($a, $b, $x = @()) { & robocopy $a $b /E /R:1 /W:1 /NFL /NDL /NJH /NJS /XD __pycache__ @x | Out-Null; if ($LASTEXITCODE -ge 8) { throw "copie impossible : $a" } }

Etape "Fermeture de MapGab et des VM"
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "mapgab\.lanceur" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if (Get-Process vmware-vmx -ErrorAction SilentlyContinue) { throw "une VM tourne encore : éteins-la (Démarrer > Arrêter dans la VM), puis relance" }

Etape "VM à copier"
$vms = @()
$pref = "$env:APPDATA\VMware\preferences.ini"
if (Test-Path $pref) {
    foreach ($m in [regex]::Matches((Get-Content $pref -Raw), 'mruVM\d+\.filename\s*=\s*"([^"]+)"')) {
        $f = $m.Groups[1].Value
        if ((Test-Path $f) -and ($f -match "(?i)win\s*ols|ecm")) { $vms += (Split-Path $f) }
    }
}
$vms = $vms | Select-Object -Unique
$vms | ForEach-Object { Write-Host "  $_  ($(TailleGo $_) Go)" }
if (-not $vms) { Write-Host "  Aucune VM WinOLS / ECM trouvée dans VMware Player." -ForegroundColor Yellow }
if ($vms -and (Get-ChildItem $vms -Filter *.vmss -ErrorAction SilentlyContinue)) { throw "une VM est en veille (suspendue) : démarre-la puis éteins-la normalement, puis relance" }

Etape "Disque externe"
Get-Volume | Where-Object { $_.DriveLetter -and $_.DriveType -in "Fixed","Removable" -and $_.DriveLetter -ne $env:SystemDrive[0] } | ForEach-Object {
    Write-Host ("  {0}:  {1}  ({2} Go libres)" -f $_.DriveLetter, $_.FileSystemLabel, [math]::Round($_.SizeRemaining/1GB,1)) }
$l = (Read-Host "Lettre du disque externe (sa partition Windows, ex. G)").Trim().TrimEnd(":").ToUpper()
if (-not (Test-Path "${l}:\Windows")) { throw "${l}: n'a pas de Windows : crée-le d'abord avec Rufus (voir LISEZMOI)" }
$dest = "${l}:\MapGab"
$modeles = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { "$env:USERPROFILE\.ollama\models" }
$besoin = (TailleGo $src) - (TailleGo "$src\.venv") + (TailleGo $modeles) + ($vms | ForEach-Object { TailleGo $_ } | Measure-Object -Sum).Sum + 1
$libre = [math]::Round((Get-PSDrive $l).Free / 1GB, 1)
Write-Host "Nécessaire : ~$([math]::Round($besoin)) Go — libre : $libre Go"
if ($libre -lt $besoin) { throw "pas assez de place sur ${l}:" }

Etape "MapGab"
Copier $src $dest @("$src\.venv", "$src\logs", "$src\bibliotheque\debug")
Remove-Item "$dest\PORTABLE" -ErrorAction SilentlyContinue

Etape "VM (peut prendre longtemps)"
foreach ($v in $vms) { Write-Host "  $(Split-Path $v -Leaf)"; Copier $v "$dest\VM\$(Split-Path $v -Leaf)" @() }

Etape "Modèles d'IA"
if (Test-Path $modeles) { Copier $modeles "$dest\poste_externe\ollama_models" }

Etape "Installateurs"
New-Item -ItemType Directory -Force "$dest\poste_externe\installateurs" | Out-Null
Get-ChildItem "$env:USERPROFILE\Downloads" -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "(?i)^vmware.*\.exe$" } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1 | Copy-Item -Destination "$dest\poste_externe\installateurs" -Verbose
if (-not (Get-ChildItem "$dest\poste_externe\installateurs" -Filter "*.exe")) {
    Write-Host "Installateur VMware absent des Téléchargements : mets-le dans $dest\poste_externe\installateurs" -ForegroundColor Yellow }

Write-Host "`nDisque prêt. Démarre maintenant un PC sur ce disque puis lance MapGab\poste_externe\2_installer_poste.bat" -ForegroundColor Green
Read-Host "Appuie sur Entrée pour fermer"
