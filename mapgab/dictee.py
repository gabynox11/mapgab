"""Dictée vocale de l'assistant, 100 % locale, sans paquet Python à compiler (le PC a Python 3.15, trop récent
pour les paquets de reconnaissance vocale) :
  - enregistrement du micro par Windows lui-même (winmm / MCI, via ctypes) ;
  - transcription par whisper.cpp (programme Windows tout prêt) et le modèle Whisper « small » en français.
Le vocabulaire du métier est donné à Whisper pour qu'il écrive juste « EDC16C39 », « WinOLS », « overboost »…
Premier usage : téléchargement du programme (quelques Mo) et du modèle (~190 Mo), une seule fois."""
import ctypes
import io
import json
import queue
import re
import subprocess
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "voix" / "whisper"
WAV = DOSSIER / "dictee.wav"
URL_VERSIONS = "https://api.github.com/repos/ggml-org/whisper.cpp/releases"
MODELES = [("ggml-small-q5_1.bin", "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin"),
           ("ggml-small.bin", "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin")]
VOCABULAIRE = ("MapGab, carto, map, stage 1, stage 2, stage 1++, palier, EDC16C39, EDC17, PCR2.1, Bosch, Siemens, "
               "WinOLS, ECM Titanium, Multiecuscan, damos, checksum, limiteur de couple, limiteur de fumée, "
               "consigne turbo, overboost, pression de rail, injection, lambda, EGT, FAP, EGR, débitmètre, N75, "
               "banc virtuel, log, Alfa Romeo GT, JTDM, Lancia Delta, Multijet, Golf, TDI, reprog, couple, Nm.")
E = {"etat": "absent", "message": "", "enreg": False}
_Q = queue.Queue()


def _exe():
    for nom in ("whisper-cli.exe", "main.exe"):
        f = next(DOSSIER.rglob(nom), None) if DOSSIER.exists() else None
        if f:
            return f
    return None


def _modele():
    for nom, _ in MODELES:
        f = DOSSIER / nom
        if f.exists() and f.stat().st_size > 50_000_000:
            return f
    return None


def etat():
    if E["etat"] == "absent" and _exe() and _modele():
        E["etat"] = "pret"
    return {"etat": E["etat"], "message": E["message"]}


def _telecharger(url, dest, log):
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "MapGab"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total, fait, dernier = int(r.headers.get("Content-Length") or 0), 0, 0
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            fait += len(b)
            if total and time.time() - dernier > 15:
                dernier = time.time()
                log(f"Dictée : téléchargement {dest.name} {100 * fait // total} %")
    tmp.replace(dest)


def installer(log=print):
    if E["etat"] in ("installation", "pret", "enregistre"):
        return
    E["etat"], E["message"] = "installation", "Installation de la dictée (une seule fois)…"

    def tache():
        try:
            DOSSIER.mkdir(parents=True, exist_ok=True)
            if not _exe():
                log("Dictée : téléchargement du programme de reconnaissance vocale (whisper.cpp)…")
                rel = json.loads(urllib.request.urlopen(urllib.request.Request(
                    URL_VERSIONS, headers={"User-Agent": "MapGab"}), timeout=30).read())
                url = None
                for r in rel:
                    for a in r.get("assets", []):
                        n = a["name"].lower()
                        if n.endswith(".zip") and "x64" in n and "bin" in n and not re.search(r"cublas|cuda|blas|openvino", n):
                            url = a["browser_download_url"]
                            break
                    if url:
                        break
                if not url:
                    raise RuntimeError("programme whisper.cpp pour Windows introuvable sur GitHub")
                data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MapGab"}),
                                              timeout=300).read()
                zipfile.ZipFile(io.BytesIO(data)).extractall(DOSSIER / "bin")
                if not _exe():
                    raise RuntimeError("whisper-cli.exe absent de l'archive")
            if not _modele():
                log("Dictée : téléchargement du modèle Whisper « small » (~190 Mo, une seule fois)…")
                for nom, url in MODELES:
                    try:
                        _telecharger(url, DOSSIER / nom, log)
                        break
                    except Exception:  # noqa
                        continue
                if not _modele():
                    raise RuntimeError("modèle Whisper non téléchargé")
            E["etat"], E["message"] = "pret", ""
            log("Dictée prête : clique sur 🎤, parle, puis clique sur ⏹")
        except Exception as ex:  # noqa
            E["etat"], E["message"] = "absent", f"Installation de la dictée impossible : {ex}"
            log(E["message"])
    threading.Thread(target=tache, daemon=True).start()


# --- enregistrement : toutes les commandes MCI passent par le même fil (MCI y tient)
def _mci(cmd):
    buf = ctypes.create_unicode_buffer(256)
    err = ctypes.windll.winmm.mciSendStringW(cmd, buf, 255, None)
    if err:
        msg = ctypes.create_unicode_buffer(256)
        ctypes.windll.winmm.mciGetErrorStringW(err, msg, 255)
        raise RuntimeError(msg.value or f"erreur micro {err}")
    return buf.value


def _fil():
    while True:
        cmd, rep = _Q.get()
        try:
            rep.put((True, [_mci(c) for c in cmd]))
        except Exception as ex:  # noqa
            rep.put((False, ex))


threading.Thread(target=_fil, daemon=True).start()


def _mci_suite(*cmds):
    rep = queue.Queue()
    _Q.put((cmds, rep))
    ok, r = rep.get(timeout=30)
    if not ok:
        raise r
    return r


def debut():
    if E["enreg"]:
        return
    try:
        _mci_suite("close dictee")
    except Exception:  # noqa
        pass
    _mci_suite("open new type waveaudio alias dictee",
               "set dictee bitspersample 16 samplespersec 16000 channels 1 alignment 2 bytespersec 32000",
               "record dictee")
    E["enreg"], E["etat"] = True, "enregistre"


def fin():
    """Arrête le micro, transcrit, renvoie le texte compris."""
    if not E["enreg"]:
        return ""
    E["enreg"], E["etat"] = False, "pret"
    DOSSIER.mkdir(parents=True, exist_ok=True)
    if WAV.exists():
        WAV.unlink()
    _mci_suite("stop dictee", f'save dictee "{WAV}"', "close dictee")
    if not WAV.exists() or WAV.stat().st_size < 16000:
        return ""
    sortie = WAV.with_suffix("")
    from .voix import runtime_vc, _sans_fenetre_erreur
    runtime_vc(_exe().parent)          # runtime Visual C++ absent sur certains PC neufs
    _sans_fenetre_erreur()
    r = subprocess.run([str(_exe()), "-m", str(_modele()), "-f", str(WAV), "-l", "fr", "-nt", "-otxt",
                        "-of", str(sortie), "--prompt", VOCABULAIRE, "-t", "4"],
                       capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    txt = Path(str(sortie) + ".txt")
    t = txt.read_text(encoding="utf-8", errors="ignore") if txt.exists() else r.stdout.decode("utf-8", "ignore")
    t = re.sub(r"\[[^\]]*\]|\([^)]*musique[^)]*\)", " ", t)          # [BLANK_AUDIO], (musique)…
    return re.sub(r"\s+", " ", t).strip()
