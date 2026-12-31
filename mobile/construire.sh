#!/bin/sh
# Construit l'APK (non signée) : ./construire.sh [release|debug]. Le code embarqué est celui suivi par Git, rien d'autre.
set -e
cd "$(dirname "$0")"
: "${ANDROID_HOME:?indique le dossier du SDK Android}"
python3 - <<'P'
import datetime, json, subprocess, zipfile, pathlib
r = pathlib.Path("..").resolve()
# -c -o --exclude-standard : fichiers suivis ou nouveaux, jamais ceux que .gitignore écarte (données personnelles)
l = subprocess.run(["git", "-C", str(r), "ls-files", "-c", "-o", "--exclude-standard", "mapgab", "savoir", "connaissances", "communaute", "donnees"],
                   capture_output=True, text=True, check=True).stdout.split("\n")
sans = ("savoir/tests/", "mapgab/outils/", "mapgab/recettes_vm/")
z = zipfile.ZipFile("app/src/main/assets/mapgab.zip", "w", zipfile.ZIP_DEFLATED)
n = 0
for f in sorted(set(filter(None, l))):
    if f.startswith(sans) or not (r / f).is_file() or f.lower().endswith((".bin", ".ori", ".a2l", ".dam", ".exe", ".msi")):
        continue
    z.write(r / f, f); n += 1
z.writestr("code_mobile.json", json.dumps({"date": datetime.datetime.now().isoformat(timespec="seconds")}))
z.close()
print(n, "fichiers embarqués")
P
T=${1:-release}; shift || true
gradle --console=plain -q "assemble$(echo "$T" | sed 's/^./\U&/')" "$@"
ls -la app/build/outputs/apk/$T/*.apk
