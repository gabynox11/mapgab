# Signe l'APK de MapGab mobile sur le poste source. La clé est créée la première fois et ne quitte jamais ce PC
# (une copie de secours va dans E:\MapGab_sauvegarde_cle, à garder pour soi).
$ErrorActionPreference = 'Stop'
$racine = Split-Path $PSScriptRoot -Parent
$cle = Join-Path $racine 'signature_apk.jks'
$mdp = Join-Path $racine 'signature_apk_mdp.txt'
$dossier = Join-Path $racine 'mobile_apk'
$brute = Join-Path $dossier 'MapGab-Mobile-a-signer.apk'
$signee = Join-Path $dossier 'MapGab-Mobile.apk'
function Stopper($t) { Write-Host "`n  $t" -ForegroundColor Red; exit 1 }

if (-not (Test-Path (Join-Path $racine 'poste_source.txt'))) { Stopper 'La signature se fait seulement sur le poste source.' }
# l'APK arrive en morceaux (transfert limité en taille) : on les recolle, l'empreinte contrôlée plus bas confirme le tout
$morceaux = @(Get-ChildItem $dossier -Filter 'MapGab-Mobile-a-signer.apk.*.part' -ErrorAction SilentlyContinue | Sort-Object Name)
if ($morceaux.Count) {
    $s = [IO.File]::Create($brute)
    try { foreach ($m in $morceaux) { $b = [IO.File]::ReadAllBytes($m.FullName); $s.Write($b, 0, $b.Length) } } finally { $s.Close() }
}
if (-not (Test-Path $brute)) { Stopper "Aucune APK à signer dans $dossier" }
$outils = Join-Path $env:LOCALAPPDATA 'VPNGab-build'
$env:JAVA_HOME = Join-Path $outils 'jdk'
$env:PATH = "$env:JAVA_HOME\bin;$env:PATH"
$keytool = Join-Path $env:JAVA_HOME 'bin\keytool.exe'
$java = Join-Path $env:JAVA_HOME 'bin\java.exe'
$signeur = Get-ChildItem (Join-Path $outils 'sdk\build-tools') -Recurse -Filter 'apksigner.jar' -ErrorAction SilentlyContinue |
    Sort-Object FullName | Select-Object -Last 1
if (-not (Test-Path $keytool) -or -not $signeur) { Stopper "Outils Android introuvables dans $outils (ceux de VPNGab et d'AlfaLog)." }

# contrôle : c'est bien l'APK construite par Claude, intacte
$attendu = (Get-Content (Join-Path $dossier 'empreinte_a_signer.txt') -Raw).Trim().ToLower()
if ((Get-FileHash $brute -Algorithm SHA256).Hash.ToLower() -ne $attendu) { Stopper "L'APK à signer a été modifiée ou est incomplète : rien n'est signé." }

if ((Test-Path $cle) -ne (Test-Path $mdp)) { Stopper "La clé et son mot de passe ne sont pas tous les deux là : reprends-les dans E:\MapGab_sauvegarde_cle." }
if (-not (Test-Path $cle)) {
    if (Test-Path 'E:\MapGab_sauvegarde_cle\signature_apk.jks') { Stopper 'Une clé existe déjà dans E:\MapGab_sauvegarde_cle : recopie-la dans MapGab au lieu d''en créer une autre.' }
    Write-Host '  Création de la clé de signature (une seule fois)…'
    $o = New-Object byte[] 32
    $r = [Security.Cryptography.RandomNumberGenerator]::Create(); $r.GetBytes($o)
    [IO.File]::WriteAllText($mdp, ([BitConverter]::ToString($o) -replace '-', ''))
    $ErrorActionPreference = 'Continue'
    & $keytool -genkeypair -keystore $cle -storetype PKCS12 -alias mapgab -keyalg RSA -keysize 4096 -validity 36500 `
        -dname 'CN=MapGab mobile' "-storepass:file" $mdp "-keypass:file" $mdp 2>&1 | Out-Null
    $ErrorActionPreference = 'Stop'
    if (-not (Test-Path $cle)) { Remove-Item $mdp; Stopper 'La clé n''a pas pu être créée.' }
    if (Test-Path 'E:\') {
        New-Item 'E:\MapGab_sauvegarde_cle' -ItemType Directory -Force | Out-Null
        Copy-Item $cle, $mdp 'E:\MapGab_sauvegarde_cle'
        Write-Host '  Copie de secours : E:\MapGab_sauvegarde_cle'
    } else { Write-Host '  Le disque E: n''est pas là : copie toi-même signature_apk.jks et signature_apk_mdp.txt en lieu sûr.' -ForegroundColor Yellow }
}

Write-Host '  Signature…'
$tmp = "$signee.tmp"
$ErrorActionPreference = 'Continue'
& $java -jar $signeur.FullName sign --ks $cle --ks-key-alias mapgab --ks-pass "file:$mdp" --out $tmp $brute
if ($LASTEXITCODE -ne 0) { Stopper 'La signature a échoué.' }
& $java -jar $signeur.FullName verify $tmp
if ($LASTEXITCODE -ne 0) { Stopper 'L''APK signée n''est pas valide.' }
$ErrorActionPreference = 'Stop'
Move-Item $tmp $signee -Force
if (Test-Path "$tmp.idsig") { Remove-Item "$tmp.idsig" }

# fiche publique : version et empreinte de l'APK signée
$v = Get-Content (Join-Path $PSScriptRoot 'version.json') -Raw | ConvertFrom-Json
$f = [ordered]@{ version = $v.nom; code = [int]$v.code; sha256 = (Get-FileHash $signee -Algorithm SHA256).Hash.ToLower(); taille = (Get-Item $signee).Length }
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'apk.json'), ($f | ConvertTo-Json))
Copy-Item $signee (Join-Path $env:USERPROFILE "Downloads\MapGab-Mobile-$($v.nom).apk") -Force
Write-Host "`n  MapGab mobile $($v.nom) est signée." -ForegroundColor Green
Write-Host "  Elle est dans Téléchargements : MapGab-Mobile-$($v.nom).apk"
