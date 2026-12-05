"""« Signaler un problème » : prépare un ticket GitHub avec un bilan de santé de l'installation.

Le rapport est anonymisé : ni fichier, ni nom de fichier, ni chemin du PC, ni nom d'utilisateur, ni numéro de
châssis, ni adresse. Le contributeur le relit avant de l'envoyer lui-même sur GitHub.
"""
import ctypes
import getpass
import importlib.metadata as md
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DEPOT = "gabynox11/mapgab"
NOUVEAU_TICKET = f"https://github.com/{DEPOT}/issues/new"
ESSENTIELS = ["mapgab/lanceur.py", "mapgab/serveur.py", "mapgab/maj.py", "mapgab/static/app.js",
              "mapgab/static/index.html", "mapgab/static/i18n.js", "requirements.txt", "lancer.bat"]
MODULES = {"numpy": "numpy", "requests": "requests", "fastapi": "fastapi", "uvicorn": "uvicorn",
           "python-multipart": "python-multipart", "plotly": "plotly", "pywebview": "pywebview",
           "pyserial": "pyserial", "pywinauto": "pywinauto"}
EXT = r"bin|ori|mod|hex|s19|srec|ols|kp|xdf|a2l|dam|csv|std|dat|org|dump|frf|sgo|zip|rar|7z|pdf|docx?|xlsx?"
VIN = re.compile(r"\b(?=[A-HJ-NPR-Z0-9]{17}\b)(?=[A-Z0-9]*\d)(?=[0-9]*[A-HJ-NPR-Z])[A-HJ-NPR-Z0-9]{17}\b")


def anonymiser(t):
    t = str(t)
    for chemin, rempl in ((str(RACINE), "<MapGab>"), (str(Path.home()), "~")):
        for c in {chemin, chemin.replace("\\", "/"), chemin.replace("\\", "\\\\")}:
            t = t.replace(c, rempl)
    try:
        u = getpass.getuser()
        if len(u) > 2:
            t = re.sub(re.escape(u), "<utilisateur>", t, flags=re.I)
    except Exception:  # noqa
        pass
    t = re.sub(r"[A-Za-z]:[\\/][^\s\"'<>|]*", "<chemin>", t)
    t = re.sub(r"[^\s\"'<>|/\\()]*\.(?:" + EXT + r")\b", "<fichier>", t, flags=re.I)
    t = VIN.sub("<VIN>", t)
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", t)
    t = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", t)
    return t


def memoire_libre_go():
    """Mémoire vive libre en Go (None si inconnue)."""
    try:
        if os.name == "nt":
            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("c", ctypes.c_ulong), ("t", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = M(); m.l = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.a / 2**30
    except Exception:  # noqa
        pass
    return None


def _memoire_go():
    try:
        if os.name == "nt":
            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("c", ctypes.c_ulong), ("t", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = M(); m.l = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return f"{m.t / 2**30:.1f} Go (libre {m.a / 2**30:.1f} Go)"
        return f"{os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2**30:.1f} Go"
    except Exception:  # noqa
        return "?"


def _version_mapgab():
    if (RACINE / "poste_source.txt").exists():
        return "poste source"
    try:
        e = json.loads((RACINE / ".maj_etat.json").read_text(encoding="utf-8"))
        return f"{e.get('version', '?')[:7]} (mise à jour du {e.get('date', '?')[:10]})"
    except Exception:  # noqa
        return "version d'origine (pas encore de mise à jour automatique)"


def _modules():
    l = []
    for nom, dist in MODULES.items():
        if nom == "pywinauto" and os.name != "nt":
            continue
        try:
            l.append(f"{nom} {md.version(dist)}")
        except md.PackageNotFoundError:
            l.append(f"{nom} MANQUANT")
    return l


def _fichiers():
    """Fichiers de MapGab manquants ou abîmés."""
    attendus = list(ESSENTIELS)
    try:
        e = json.loads((RACINE / ".maj_etat.json").read_text(encoding="utf-8"))
        attendus += [f for f in e.get("fichiers", []) if f.startswith(("mapgab/", "connaissances/", "savoir/"))]
    except Exception:  # noqa
        pass
    manquants = sorted({f for f in attendus if not (RACINE / f).exists()})
    abimes = []
    for f in sorted((RACINE / "mapgab").rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        try:
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except Exception as ex:  # noqa
            abimes.append(f"{f.relative_to(RACINE).as_posix()} ({type(ex).__name__})")
    return manquants, abimes


def _ecriture(dossier):
    try:
        (RACINE / dossier).mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=RACINE / dossier):
            pass
        return "ok"
    except Exception as e:  # noqa
        return f"IMPOSSIBLE ({type(e).__name__})"


def _ollama():
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as r:
            m = [x.get("name") for x in json.loads(r.read()).get("models", [])]
        return "lancé, modèles : " + (", ".join(m) if m else "aucun")
    except Exception:  # noqa
        return "non joignable sur ce PC (l'assistant IA ne marche pas, le reste oui)"


def bilan():
    manquants, abimes = _fichiers()
    try:
        libre = shutil.disk_usage(RACINE).free / 2**30
    except Exception:  # noqa
        libre = -1
    try:
        from . import langue
        lg = langue.get()
    except Exception:  # noqa
        lg = "?"
    return {
        "MapGab": _version_mapgab(),
        "Windows": platform.platform(),
        "Python": f"{sys.version.split()[0]} ({platform.architecture()[0]})",
        "Mémoire": _memoire_go(),
        "Disque libre": f"{libre:.0f} Go" if libre >= 0 else "?",
        "Modules": ", ".join(_modules()),
        "Fichiers MapGab manquants": ", ".join(manquants) or "aucun",
        "Fichiers MapGab abîmés": ", ".join(abimes) or "aucun",
        "Écriture dans fichiers / bibliotheque": f"{_ecriture('fichiers')} / {_ecriture('bibliotheque')}",
        "xdfkit (export map pack)": "présent" if (RACINE / "outils" / "xdfkit" / "xdfkit.exe").exists() else "absent",
        "Ollama": _ollama(),
        "Langue": lg,
    }


def _calculateur(S):
    i = S.ident or {}
    if not S.nom:
        return "aucun fichier ouvert", {}
    morceaux = [str(i.get(k)) for k in ("constructeur", "famille", "logiciel_bosch", "taille_info") if i.get(k)]
    moteur = {}
    if S.profil:
        moteur = {k: v for k, v in (S.profil.get("moteur") or {}).items() if isinstance(v, (int, float, str)) and len(str(v)) < 40}
        morceaux.append(f"profil : {len(S.profil.get('cartes') or {})} rôles de cartes renseignés")
    return " · ".join(morceaux) or "inconnu", moteur


def _journal(S, n=40):
    ev = list(S.evts)
    importants = [e for e in ev if e.get("type") in ("danger", "attention")][-20:]
    derniers = ev[-n:]
    vus, lignes = set(), []
    for e in sorted(importants + derniers, key=lambda e: e.get("n", 0)):
        if e.get("n") in vus:
            continue
        vus.add(e.get("n"))
        lignes.append(f"{e.get('h', '')} [{e.get('type', '')}] {e.get('texte', '')}")
    log = RACINE / "mapgab.log"
    if log.exists():
        try:
            queue = log.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
            lignes += ["", "--- mapgab.log (fin) ---"] + queue
        except OSError:
            pass
    return "\n".join(lignes)


def rapport(S, onglet="", description=""):
    b = bilan()
    calc, moteur = _calculateur(S)
    sante = "\n".join(f"- **{k}** : {v}" for k, v in b.items())
    if moteur:
        sante += "\n- **Profil moteur** : " + ", ".join(f"{k}={v}" for k, v in moteur.items())
    alertes = [k for k, v in b.items() if "MANQUANT" in str(v) or "IMPOSSIBLE" in str(v)
               or (k.startswith("Fichiers") and v != "aucun")]
    quoi = (description.strip() or "(à décrire)") + f"\n\nOnglet : {onglet or '?'}"
    if alertes:
        quoi += "\n\n⚠️ Bilan : problème détecté sur " + ", ".join(alertes)
    champs = {
        "quoi": anonymiser(quoi),
        "calculateur": anonymiser(calc),
        "journal": anonymiser(_journal(S)),
        "version": anonymiser(f"{b['Windows']} / MapGab {b['MapGab']}"),
    }
    sante = anonymiser(sante)
    titre = anonymiser(f"[{onglet or 'MapGab'}] " + (description.strip().splitlines() or ["Problème"])[0][:80])
    texte = (f"## {titre}\n\n{champs['quoi']}\n\n**Calculateur** : {champs['calculateur']}\n\n"
             f"### Bilan de santé\n{sante}\n\n### Journal\n```\n{champs['journal']}\n```\n")
    # le bilan va dans le champ « journal » du modèle de ticket, devant le journal lui-même
    entete, journal, tronque = "Bilan de santé :\n" + sante.replace("**", "") + "\n\nJournal :\n", champs["journal"], False
    params = {"template": "1_bug.yml", "title": titre, "quoi": champs["quoi"], "calculateur": champs["calculateur"],
              "version": champs["version"], "journal": entete + journal}
    url = NOUVEAU_TICKET + "?" + urllib.parse.urlencode(params)
    while len(url) > 7500 and len(journal) > 300:      # limite de longueur des adresses : on garde la fin du journal
        journal, tronque = journal[600:], True
        params["journal"] = entete + "…(début tronqué : le rapport complet a été copié, colle-le si besoin)\n" + journal
        url = NOUVEAU_TICKET + "?" + urllib.parse.urlencode(params)
    return {"titre": titre, "texte": texte, "url": url, "alertes": alertes, "tronque": tronque}
