"""Dossier d'échange UNIQUE entre MapGab et les logiciels de cartographie (WinOLS, ECM Titanium), en VM ou sur le PC.

Chaque carto glissée dans MapGab y est copiée sous le nom fixe « carto.bin » : WinOLS (démo, licence ou VM) et ECM
Titanium (VM) lisent tous ce même fichier, donc toujours la même carto que MapGab.

Où est ce dossier :
  1. réglage explicite (bibliotheque/echange.json : {"dossier": "…"}) ;
  2. sinon, si la VM WinOLS partage un dossier « log_app_beta » (choix de l'utilisateur) : <ce dossier>\\MapGab_cartos ;
  3. sinon : <dossier MapGab>\\echange_vm (créé tout seul, chez tous les utilisateurs).
Dans chaque VM, le dossier partagé « MapGab » est dirigé vers ce dossier : \\\\vmware-host\\Shared Folders\\MapGab\\carto.bin
(VMware) ou \\\\vboxsvr\\MapGab\\carto.bin (VirtualBox)."""
import json
import re
import shutil
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DEFAUT = RACINE / "echange_vm"
REGLAGE = RACINE / "bibliotheque" / "echange.json"
NOM = "carto.bin"


def _partage_log_app_beta():
    """Dossier hôte du partage « log_app_beta » de la VM WinOLS (VMware), s'il existe."""
    try:
        from . import vmwinols
        txt = Path(vmwinols.vmx()).read_text(encoding="utf-8", errors="ignore")
        noms = dict(re.findall(r'^(sharedFolder\d+)\.guestName\s*=\s*"([^"]+)"', txt, re.M))
        hotes = dict(re.findall(r'^(sharedFolder\d+)\.hostPath\s*=\s*"([^"]+)"', txt, re.M))
        for k, n in noms.items():
            if n.lower() == "log_app_beta" and hotes.get(k) and Path(hotes[k]).exists():
                return Path(hotes[k])
    except Exception:  # noqa
        pass
    return None


def dossier():
    """Le dossier d'échange (créé s'il manque)."""
    d = None
    try:
        r = json.loads(REGLAGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    if r.get("dossier") and Path(r["dossier"]).parent.exists():
        d = Path(r["dossier"])
    if d is None:
        lab = _partage_log_app_beta()
        if lab:
            d = lab / "MapGab_cartos"
            if r.get("dernier") != str(d):            # retenu : reste le même si la VM est momentanément absente
                try:
                    REGLAGE.parent.mkdir(parents=True, exist_ok=True)
                    REGLAGE.write_text(json.dumps({**r, "dernier": str(d)}, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
        elif r.get("dernier") and Path(r["dernier"]).parent.exists():
            d = Path(r["dernier"])
        else:
            d = DEFAUT
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = DEFAUT
        d.mkdir(parents=True, exist_ok=True)
    return d


def chemin_vm():
    """Dossiers à ouvrir dans la VM WinOLS sous « Shared Folders » pour arriver à carto.bin."""
    d = dossier()
    lab = _partage_log_app_beta() or (d.parent if d.parent.name.lower() == "log_app_beta" else None)
    if lab:
        try:
            rel = d.relative_to(lab)
            return ["log_app_beta"] + list(rel.parts)
        except ValueError:
            pass
    return ["MapGab"]


def deposer(chemin):
    """Copie la carto dans le dossier d'échange sous le nom fixe carto.bin (l'ancienne est remplacée)."""
    d = dossier()
    for f in d.glob("carto*"):
        try:
            f.unlink()
        except OSError:
            pass
    dest = d / NOM
    shutil.copy2(chemin, dest)
    return dest


def regler(nouveau):
    """Choix du dossier par l'utilisateur ("" = automatique)."""
    REGLAGE.parent.mkdir(parents=True, exist_ok=True)
    REGLAGE.write_text(json.dumps({"dossier": str(nouveau or "")}, ensure_ascii=False), encoding="utf-8")
    return dossier()
