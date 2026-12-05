"""Chemins des logiciels de machines virtuelles (VMware vmrun / vmplayer, VirtualBox VBoxManage) et lettre du
dossier partagé « MapGab » vu depuis la VM ECM Titanium.

Réglables dans l'onglet Bibliothèque ; enregistrés dans bibliotheque/config.json, clé « chemins ».
Ordre de recherche de chaque programme : chemin réglé -> emplacements habituels de Windows -> PATH.
Un champ vide veut dire « trouver automatiquement ».
"""
import json
import os
import re
import shutil
from pathlib import Path, PureWindowsPath

RACINE = Path(__file__).resolve().parent.parent
CONFIG = RACINE / "bibliotheque" / "config.json"

_PF = os.environ.get("ProgramFiles") or r"C:\Program Files"
_PF86 = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"

# clé -> (nom du programme, emplacements habituels, dans l'ordre)
PROGRAMMES = {
    "vmrun": ("vmrun", [_PF86 + r"\VMware\VMware Workstation\vmrun.exe",
                        _PF + r"\VMware\VMware Workstation\vmrun.exe",
                        _PF86 + r"\VMware\VMware Player\vmrun.exe"]),
    "vmplayer": ("vmplayer", [_PF86 + r"\VMware\VMware Workstation\vmplayer.exe",
                              _PF + r"\VMware\VMware Workstation\vmplayer.exe",
                              _PF86 + r"\VMware\VMware Player\vmplayer.exe"]),
    "vboxmanage": ("VBoxManage", [_PF + r"\Oracle\VirtualBox\VBoxManage.exe",
                                  _PF86 + r"\Oracle\VirtualBox\VBoxManage.exe"]),
}
LECTEUR_VM = "Z:"          # lettre du dossier partagé « MapGab » dans la VM ECM (Windows XP)


def _lire_config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:  # noqa  (fichier absent ou abîmé : réglages par défaut)
        return {}


def _nettoyer(p):
    """Chemin collé depuis l'Explorateur (« Copier en tant que chemin ») : guillemets et espaces retirés."""
    return str(p or "").strip().strip('"').strip()


def _nom_valide(cle, p):
    """Le chemin réglé doit bien désigner le programme attendu (vmrun.exe…) : MapGab le lance, on n'accepte
    pas n'importe quel exécutable."""
    nom = PureWindowsPath(p).name.lower()
    attendu = PROGRAMMES[cle][0].lower()
    return nom in (attendu, attendu + ".exe")


def _lettre(v):
    v = _nettoyer(v).rstrip("\\/").upper()
    if re.fullmatch(r"[A-Z]", v):
        v += ":"
    return v if re.fullmatch(r"[A-Z]:", v) else LECTEUR_VM


def reglages():
    """Réglages tels qu'enregistrés (vide = automatique)."""
    r = _lire_config().get("chemins") or {}
    out = {cle: _nettoyer(r.get(cle)) for cle in PROGRAMMES}
    out["lecteur_vm"] = _lettre(r.get("lecteur_vm", LECTEUR_VM))
    return out


def _candidats(cle):
    nom, places = PROGRAMMES[cle]
    regle = reglages()[cle]
    c = ([regle] if regle and _nom_valide(cle, regle) else []) + places
    w = shutil.which(nom)
    if w:
        c.append(w)
    return list(dict.fromkeys(c))


def trouver(cle):
    """Chemin du programme s'il existe sur ce PC, sinon None."""
    return next((p for p in _candidats(cle) if Path(p).is_file()), None)


def chemin(cle):
    """Chemin à utiliser : celui qui existe, sinon le premier candidat (le message « introuvable » reste parlant)."""
    return trouver(cle) or _candidats(cle)[0]


def lecteur_vm():
    return reglages()["lecteur_vm"]


def carto_dans_vm():
    """Chemin de carto.bin vu depuis la VM ECM, par la lettre du dossier partagé (Z:\\MapGab\\carto.bin)."""
    return lecteur_vm() + r"\MapGab\carto.bin"


def etat():
    """Pour l'onglet Bibliothèque : réglage, chemin réellement trouvé et éventuel problème, pour chaque programme."""
    r = reglages()
    out = {"lecteur_vm": r["lecteur_vm"]}
    for cle in PROGRAMMES:
        pb = ""
        if r[cle] and not _nom_valide(cle, r[cle]):
            pb = f"ce n'est pas {PROGRAMMES[cle][0]}.exe : réglage ignoré"
        elif r[cle] and not Path(r[cle]).is_file():
            pb = "fichier introuvable (disque débranché ?) : recherche automatique"
        out[cle] = {"regle": r[cle], "trouve": trouver(cle) or "", "probleme": pb}
    return out


def sauver(nouveaux: dict):
    """Enregistre les chemins dans bibliotheque/config.json sans toucher aux autres réglages de la Bibliothèque."""
    from . import biblio
    cfg = biblio.config()
    ch = dict(cfg.get("chemins") or {})
    for cle in PROGRAMMES:
        if cle in nouveaux:
            ch[cle] = _nettoyer(nouveaux[cle])
    if "lecteur_vm" in nouveaux:
        ch["lecteur_vm"] = _lettre(nouveaux["lecteur_vm"])
    cfg["chemins"] = ch
    biblio.sauver_config(cfg)
    return etat()
