"""Annonces vocales de MapGab.

Voix naturelle par défaut : Piper (synthèse neuronale libre, licence MIT), qui tourne entièrement sur le PC,
sans Internet une fois installé. MapGab télécharge une seule fois le programme (≈ 20 Mo) et la voix choisie
(≈ 60 Mo) dans MapGab\\voix. Si Piper n'est pas disponible, retour à la voix Windows (Hortense).
Les phrases déjà dites sont gardées en cache : elles sont rejouées instantanément."""
import hashlib
import io
import json
import queue
import subprocess
import threading
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "voix"                 # hors du dossier du code : un téléchargement ne relance pas MapGab
_ANCIEN = Path(__file__).resolve().parent / "outils" / "piper"
try:                                       # voix déjà téléchargées à l'ancien endroit : on les garde
    if _ANCIEN.exists() and not DOSSIER.exists():
        _ANCIEN.rename(DOSSIER)
except OSError:
    pass
try:                                       # restes de téléchargements interrompus dont la voix est déjà complète
    for _p in DOSSIER.glob("*.part"):
        if _p.with_suffix("").exists():
            _p.unlink()
except OSError:
    pass
CACHE = RACINE / "bibliotheque" / "voix_cache"
CONFIG = RACINE / "bibliotheque" / "voix.json"
URL_PIPER = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
URL_VOIX = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/fr/fr_FR/{n}/{q}/fr_FR-{n}-{q}.{ext}"
# clé -> (libellé, modèle, qualité, n° de locuteur). Un modèle téléchargé sert à toutes ses voix (ex. MLS : 12 voix
# pour un seul téléchargement). Tout reste dans MapGab\voix : jamais retéléchargé.
VOIX = {
    "siwis": ("Siwis — femme, douce", "siwis", "medium", None),
    "jessica": ("Jessica — femme, posée", "upmc", "medium", 0),
    "pierre": ("Pierre — homme, posé", "upmc", "medium", 1),
    "tom": ("Tom — homme, dynamique", "tom", "medium", None),
    "gilles": ("Gilles — homme, grave", "gilles", "low", None),
    **{f"mls{k}": (f"Lecteur MLS n° {k + 1} — voix de livre audio", "mls", "medium", k) for k in range(12)},
    "windows": ("Voix Windows (Hortense)", None, None, None),
}
_file = queue.Queue()
_etat = {"installation": None, "erreur": None}
_SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def reglages():
    try:
        r = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:  # noqa
        r = {}
    r.setdefault("voix", "siwis")
    r.setdefault("vitesse", 1.0)
    r.setdefault("salutation", True)
    return r


def sauver(r):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")


def _exe():
    p = DOSSIER / "piper" / "piper.exe"
    return p if p.exists() else None


def _modele(cle):
    _, n, q, _ = VOIX[cle]
    return (DOSSIER / f"fr_FR-{n}-{q}.onnx") if n else None


def installee(cle):
    if VOIX.get(cle, (0, None))[1] is None:
        return True
    m = _modele(cle)
    return bool(_exe() and m.exists() and Path(str(m) + ".json").exists())


def installer(cle, log=print):
    """Télécharge Piper et la voix (une seule fois). Aucun droit administrateur, rien hors du dossier MapGab."""
    import requests
    if VOIX.get(cle, (0, None))[1] is None or installee(cle):
        return True
    _etat.update(installation=cle, erreur=None)
    try:
        DOSSIER.mkdir(parents=True, exist_ok=True)
        if not _exe():
            log("Voix naturelle : téléchargement du moteur Piper (≈ 20 Mo, une seule fois)…")
            r = requests.get(URL_PIPER, timeout=120)
            r.raise_for_status()
            zipfile.ZipFile(io.BytesIO(r.content)).extractall(DOSSIER)
        _, n, q, _ = VOIX[cle]
        for ext in ("onnx.json", "onnx"):
            f = DOSSIER / f"fr_FR-{n}-{q}.{ext}"
            if not f.exists():
                log(f"Voix naturelle : téléchargement de la voix « {VOIX[cle][0]} » (une seule fois)…")
                r = requests.get(URL_VOIX.format(n=n, q=q, ext=ext), timeout=600)
                r.raise_for_status()
                tmp = f.with_suffix(f.suffix + ".part")          # jamais de fichier à moitié téléchargé
                tmp.write_bytes(r.content)
                tmp.replace(f)
        log(f"Voix naturelle prête : {VOIX[cle][0]}")
        return True
    except Exception as e:  # noqa
        _etat["erreur"] = str(e)
        log(f"Voix naturelle non installée ({e}) : la voix Windows reste utilisée")
        return False
    finally:
        _etat["installation"] = None


DLL_RUNTIME = ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll")


def _runtime_pret():
    return runtime_vc(_exe().parent)


def runtime_vc(d):
    """Piper (et whisper pour la dictée) a besoin du runtime Visual C++ (msvcp140.dll). Absent sur certains PC neufs : on copie à côté de
    piper.exe les DLL fournies avec MapGab (module msvc-runtime, Python intégré). Sans elles, pas de Piper : la voix
    Windows prend le relais, sans fenêtre d'erreur."""
    import os
    import shutil
    import sys
    d = Path(d)
    if (d / "msvcp140.dll").exists():
        return True
    systeme = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "msvcp140.dll"
    if systeme.exists():
        return True
    sources = [Path(p) for b in {sys.prefix, sys.base_prefix} for p in (b, Path(b) / "Scripts", Path(b) / "DLLs")]
    for nom in DLL_RUNTIME:
        f = next((s / nom for s in sources if (s / nom).exists()), None)
        if f and not (d / nom).exists():
            try:
                shutil.copy2(f, d / nom)
            except OSError:
                pass
    return (d / "msvcp140.dll").exists()


def _sans_fenetre_erreur():
    """Une DLL manquante ne doit jamais ouvrir de fenêtre « Erreur système » : l'échec revient à MapGab."""
    try:
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
    except Exception:  # noqa
        pass


def _wav_piper(texte, cle, vitesse):
    """Fabrique (ou reprend du cache) le fichier son de la phrase."""
    CACHE.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(f"{cle}|{vitesse}|{texte}".encode()).hexdigest()[:20]
    wav = CACHE / f"{h}.wav"
    if wav.exists():
        return wav
    if not _runtime_pret():
        return None
    _sans_fenetre_erreur()
    _, n, _q, loc = VOIX[cle]
    cmd = [str(_exe()), "--model", str(_modele(cle)), "--output_file", str(wav), "--length_scale", f"{1 / max(0.6, vitesse):.2f}",
           "--sentence_silence", "0.25"]
    if loc is not None:
        cmd += ["--speaker", str(loc)]
    subprocess.run(cmd, input=texte.encode("utf-8"), capture_output=True, timeout=60, creationflags=_SANS_FENETRE,
                   cwd=str(_exe().parent))
    return wav if wav.exists() and wav.stat().st_size > 1000 else None


def _windows(texte):
    cmd = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
           "$vs = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'fr*' }; "
           "$v = ($vs | Where-Object { $_.VoiceInfo.Gender -eq 'Female' } | Select-Object -First 1); "
           "if (-not $v) { $v = $vs | Select-Object -First 1 }; if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; "
           "$s.Speak('" + texte.replace("'", "''") + "')")
    subprocess.run(["powershell", "-NoProfile", "-Command", cmd], timeout=120, creationflags=_SANS_FENETRE)


def _telephone(texte, vitesse):
    from java import jclass                                      # MapGab mobile : la voix du téléphone
    jclass("fr.mapgab.mobile.Voix").dire(texte, float(vitesse))


def _boucle():
    import winsound
    while True:
        texte, cle_essai, vit_essai = _file.get()
        try:
            r = reglages()
            cle = cle_essai if cle_essai in VOIX else (r["voix"] if r["voix"] in VOIX else "siwis")
            vit = float(vit_essai or r.get("vitesse", 1.0))
            wav = None
            if VOIX[cle][1] and installee(cle):
                wav = _wav_piper(texte, cle, vit)
            if wav:
                winsound.PlaySound(str(wav), winsound.SND_FILENAME)     # une annonce après l'autre, sans chevauchement
            else:
                _windows(texte)
        except Exception:  # noqa
            try:
                winsound.MessageBeep()
            except Exception:  # noqa
                pass


_fil = None


def dire(texte, cle=None, vitesse=None):
    """Ajoute l'annonce à la file (lue dans l'ordre, jamais deux à la fois). cle / vitesse : pour un essai d'écoute
    avec une autre voix que celle choisie, sans changer le réglage."""
    global _fil
    if not texte:
        return
    from . import MOBILE
    if MOBILE:
        return _telephone(str(texte), vitesse or reglages().get("vitesse", 1.0))
    if _fil is None or not _fil.is_alive():
        _fil = threading.Thread(target=_boucle, daemon=True)
        _fil.start()
    _file.put((str(texte), cle, vitesse))


def etat():
    r = reglages()
    return {"choix": r["voix"], "vitesse": r["vitesse"], "salutation": r["salutation"], "installation": _etat["installation"], "erreur": _etat["erreur"],
            "voix": [{"cle": k, "libelle": v[0], "installee": installee(k)} for k, v in VOIX.items()]}
