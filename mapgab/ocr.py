"""Lecture de l'écran (OCR) pour piloter WinOLS et la VM ECM, sans dépendre d'un seul moteur.

1. Capture de la zone en Python (API Windows, pas de module à installer), agrandie ×k pour une lecture nette.
2. Moteur 1 : OCR intégré à Windows (via PowerShell, rien à installer).
3. Moteur 2 si le 1 échoue : Tesseract, installé automatiquement par winget la première fois.
L'OCR de Windows est repris à chaque lecture : un raté (PC chargé) ne vaut que pour l'image en cours. Avant, le moteur de
secours, bien moins bon, était gardé jusqu'à la fermeture de MapGab et plus rien n'était reconnu dans les VM.
"""
import copy
import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).resolve().parent / "outils" / "ocr.ps1"
TMP = Path(tempfile.gettempdir())
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ETAT = {"moteur": None, "erreurs": {}, "rates": 0, "pause": 0.0, "sans_windows": False, "secours": 0.0, "dit": 0.0}
DELAI_WINDOWS, PAUSE = 60, 60         # secondes ; après 2 ratés de suite, Windows souffle un peu avant d'être rappelé
AVERTIR = None                        # fonction (texte) posée par le serveur : message dans le journal de MapGab
DERNIER = {"img": None, "lignes": [], "zone": None, "gris": None}
TESS_CHEMINS = [r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"]


class OcrIndisponible(Exception):
    pass


ERREURS = (OcrIndisponible, OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError)


def message(depuis=600):
    """Phrase claire si la lecture d'écran a dû se passer de Windows ces dernières minutes, sinon ''."""
    if ETAT["sans_windows"] or time.time() - ETAT["secours"] > depuis:
        return ""
    return ("La lecture d'écran de Windows n'a pas répondu (PC trop chargé ?) : MapGab a lu avec l'outil de secours, bien "
            "moins précis. Passe le PC en mode performance, ferme ce qui est inutile et relance l'analyse.")


def _essayer(img, x, y, k):
    """Windows d'abord, à chaque image ; Tesseract en secours pour cette image seulement."""
    ordre = ["windows", "tesseract"]
    if ETAT["sans_windows"] or time.time() < ETAT["pause"]:
        ordre.reverse()
    for m in ordre:
        debut = time.time()
        try:
            res = MOTEURS[m](img, x, y, k)
        except ERREURS as e:
            ETAT["erreurs"][m] = str(e)
            if m == "windows":
                ETAT["rates"] += 1
                if "aucune langue OCR" in str(e) or isinstance(e, FileNotFoundError):
                    ETAT["sans_windows"] = True             # Windows n'a pas cet outil : inutile d'insister
                elif isinstance(e, subprocess.TimeoutExpired):
                    from . import attente
                    attente.ajouter(time.time() - debut)
                if ETAT["rates"] >= 2:
                    ETAT["pause"] = time.time() + PAUSE
            continue
        ETAT["moteur"] = m
        if m == "windows":
            ETAT["rates"], ETAT["pause"] = 0, 0.0
        elif not ETAT["sans_windows"]:
            ETAT["secours"] = time.time()
            from . import attente
            attente.ajouter(time.time() - debut)            # le secours est lent : ce n'est pas la faute de la VM
            if AVERTIR and time.time() - ETAT["dit"] > 300:
                ETAT["dit"] = time.time()
                try:
                    AVERTIR(message())
                except Exception:  # noqa — un message ne doit jamais casser une lecture
                    pass
        return res
    return None


def _dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa
            pass


def capture(x, y, w, h, k=3):
    """Capture d'écran d'une zone -> fichier BMP agrandi ×k (niveaux de gris, contraste renforcé)."""
    _dpi()
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    hdc = u.GetDC(0)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    g.BitBlt(mdc, 0, 0, w, h, hdc, x, y, 0x00CC0020)

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                    ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32), ("a", ctypes.c_int32), ("b", ctypes.c_int32),
                    ("c", ctypes.c_uint32), ("d", ctypes.c_uint32)]
    bi = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(0, hdc)
    img = np.frombuffer(buf.raw, np.uint8).reshape(h, w, 4)[:, :, :3].astype(np.float32)
    gris = img @ np.array([0.114, 0.587, 0.299], np.float32)
    # texte clair sur fond sombre (WinOLS : blanc sur bleu) -> on inverse pour avoir du noir sur blanc
    if np.median(gris) < 128:
        gris = 255 - gris
    lo, hi = np.percentile(gris, 2), np.percentile(gris, 98)
    gris = np.clip((gris - lo) * 255.0 / max(hi - lo, 1), 0, 255).astype(np.uint8)
    DERNIER["gris"] = gris
    return _ecrire_bmp(np.repeat(np.repeat(gris, k, 0), k, 1), TMP / f"mapgab_ocr_{os.getpid()}_{threading.get_ident()}.bmp")


def lire_image(image, k=None):
    """Texte d'une image PIL (écran d'une VM reçu par VNC) : [{t, x, y, mots}] en pixels de l'image."""
    k = k or (3 if image.width <= 1400 else 2)          # petites polices Windows 7 : agrandies ×3
    rgb = np.asarray(image.convert("RGB"), np.float32)
    gris = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    if np.median(gris) < 128:
        gris = 255 - gris
    lo, hi = np.percentile(gris, 2), np.percentile(gris, 98)
    gris = np.clip((gris - lo) * 255.0 / max(hi - lo, 1), 0, 255).astype(np.uint8)
    DERNIER["gris"] = gris
    cle = (gris.shape, k, hashlib.sha1(gris.tobytes()).digest())
    if cle == DERNIER.get("cle") and ETAT["moteur"] == "windows":       # écran inchangé, déjà bien lu : même texte
        return copy.deepcopy(DERNIER["lues"])
    DERNIER["cle"] = None
    img = _ecrire_bmp(np.clip(_bilineaire(gris.astype(np.float32), k), 0, 255).astype(np.uint8),
                      TMP / f"mapgab_ocr_{os.getpid()}_{threading.get_ident()}.bmp")
    DERNIER["img"] = str(img)
    res = _essayer(img, 0, 0, k)
    if res is not None:
        DERNIER["lignes"], DERNIER["zone"] = res, [0, 0, image.width, image.height, k]
        DERNIER["cle"], DERNIER["lues"] = cle, copy.deepcopy(res)
        return res
    raise OcrIndisponible("aucun moteur de lecture d'écran")


def _bilineaire(a, k):
    H, W = a.shape
    ys, xs = np.linspace(0, H - 1, H * k), np.linspace(0, W - 1, W * k)
    # tout en float32 (le float64 doublait la mémoire : « Unable to allocate » avec les VM ouvertes)
    x0 = np.floor(xs).astype(int); x1 = np.minimum(x0 + 1, W - 1); fx = (xs - x0).astype(np.float32)
    y0 = np.floor(ys).astype(int); y1 = np.minimum(y0 + 1, H - 1); fy = (ys - y0).astype(np.float32)[:, None]
    a = a.astype(np.float32, copy=False)
    l = a[:, x0] * (1 - fx) + a[:, x1] * fx
    out = l[y0]
    out *= (1 - fy)
    out += l[y1] * fy
    return out


def _seuil_local(a, r=24, c=10):
    """Noir là où le pixel est plus sombre que la moyenne de son voisinage : texte net même sur un fond dégradé."""
    H, W = a.shape
    S = np.pad(a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    y0 = np.clip(np.arange(H) - r, 0, H); y1 = np.clip(np.arange(H) + r + 1, 0, H)
    x0 = np.clip(np.arange(W) - r, 0, W); x1 = np.clip(np.arange(W) + r + 1, 0, W)
    tot = S[y1][:, x1] - S[y0][:, x1] - S[y1][:, x0] + S[y0][:, x0]
    n = (y1 - y0)[:, None] * (x1 - x0)[None, :]
    return np.where(a < tot / n - c, 0, 255).astype(np.uint8)


def _ecrire_bmp(gris, f):
    H, W = gris.shape
    rgb = np.repeat(gris[:, :, None], 3, 2)[::-1]                       # BMP : de bas en haut
    pad = (4 - (W * 3) % 4) % 4
    lignes = b"".join(r.tobytes() + b"\0" * pad for r in rgb)
    with open(f, "wb") as fh:
        fh.write(b"BM" + struct.pack("<IHHI", 54 + len(lignes), 0, 0, 54))
        fh.write(struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(lignes), 2835, 2835, 0, 0))
        fh.write(lignes)
    return f


def _windows(img, x, y, k):
    out = TMP / f"mapgab_ocr_{os.getpid()}_{threading.get_ident()}.json"      # un fichier par lecture en cours
    err = Path(str(out) + ".err")
    for f in (out, err):
        f.unlink(missing_ok=True)
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
                        str(img), str(out)], capture_output=True, timeout=DELAI_WINDOWS, creationflags=SANS_FENETRE)
    if r.returncode != 0 or not out.exists():
        detail = err.read_text(encoding="utf-8-sig", errors="ignore") if err.exists() else ""
        detail = detail or (r.stderr or b"").decode("cp850", "ignore") or (r.stdout or b"").decode("cp850", "ignore")
        raise OcrIndisponible(" ".join(detail.split())[:300] or f"code {r.returncode}")
    d = json.loads(out.read_text(encoding="utf-8-sig") or "[]")
    out.unlink(missing_ok=True)
    d = d if isinstance(d, list) else [d]
    out = []
    for l in d:
        mots = []
        for m in (l.get("m") or []):
            try:
                mots.append([int(x + float(m[0]) / k), str(m[1])])
            except (TypeError, ValueError, IndexError):
                pass
        out.append({"t": str(l.get("t", "")), "x": int(x + float(l["x"]) / k), "y": int(y + float(l["y"]) / k), "mots": mots})
    return out


def tesseract_exe():
    t = shutil.which("tesseract")
    return t or next((c for c in TESS_CHEMINS if Path(c).exists()), None)


def installer_tesseract(log=print):
    if tesseract_exe():
        return True
    from . import PORTABLE
    if PORTABLE:
        return False
    log("Installation du moteur de lecture d'écran Tesseract (gratuit, une seule fois)…")
    r = subprocess.run(["winget", "install", "--id", "UB-Mannheim.TesseractOCR", "-e", "--silent",
                        "--accept-package-agreements", "--accept-source-agreements"],
                       capture_output=True, timeout=900, creationflags=SANS_FENETRE)
    ok = bool(tesseract_exe())
    log("Tesseract installé" if ok else f"Installation de Tesseract impossible (code {r.returncode})")
    return ok


def _tesseract_une(exe, img, x, y, k):
    r = subprocess.run([exe, str(img), "stdout", "-l", "eng", "--psm", "11", "tsv"], capture_output=True, timeout=120,
                       creationflags=SANS_FENETRE)
    if r.returncode != 0:
        raise OcrIndisponible((r.stderr or b"").decode("utf-8", "ignore")[:200])
    lignes = {}
    for l in r.stdout.decode("utf-8", "ignore").splitlines()[1:]:
        c = l.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        cle = (c[2], c[3], c[4])
        g, t, hh = int(c[6]), int(c[7]), int(c[9])
        lignes.setdefault(cle, []).append((g, t + hh / 2, c[11]))
    out = []
    for mots in lignes.values():
        mots.sort()
        out.append({"t": " ".join(m[2] for m in mots), "x": int(x + mots[0][0] / k), "y": int(y + mots[0][1] / k),
                    "mots": [[int(x + m[0] / k), m[2]] for m in mots]})
    # --psm 11 coupe parfois une ligne en morceaux : on recolle ceux qui sont sur la même hauteur
    out.sort(key=lambda d: (d["y"], d["x"]))
    fus = []
    for d in out:
        if fus and abs(fus[-1]["y"] - d["y"]) <= 4 and 0 <= d["x"] - fus[-1]["x"] < 600:
            fus[-1]["t"] += " " + d["t"]
            fus[-1]["mots"] = fus[-1].get("mots", []) + d.get("mots", [])
        else:
            fus.append(dict(d))
    return fus


def _tesseract(img, x, y, k):
    """Deux lectures (seuil global et seuil local) réunies : l'une lit les boutons, l'autre le texte sur image."""
    exe = tesseract_exe()
    if not exe:
        raise OcrIndisponible("Tesseract absent")
    g = DERNIER.get("gris")
    if g is None:
        return _tesseract_une(exe, img, x, y, k)
    kk = 2 if g.size > 1500000 else 3
    agr = _bilineaire(g.astype(np.float32), kk)
    res = []
    for nom, b in (("g", np.where(agr > 150, 255, 0).astype(np.uint8)), ("l", _seuil_local(agr, r=12 * kk, c=10))):
        res += _tesseract_une(exe, _ecrire_bmp(b, TMP / f"mapgab_ocr_{nom}_{os.getpid()}_{threading.get_ident()}.bmp"), x, y, kk)
    vus, out = set(), []
    for d in res:
        cle = (d["t"].strip().lower(), d["x"] // 6, d["y"] // 6)
        if cle not in vus:
            vus.add(cle); out.append(d)
    return out


MOTEURS = {"windows": _windows, "tesseract": _tesseract}


DERNIER = {"img": None, "lignes": [], "zone": None, "gris": None}
DEBUG = Path(__file__).resolve().parent.parent / "bibliotheque" / "debug"


def garder_debug(nom):
    """Copie la dernière capture et ce qui y a été lu, pour comprendre un échec de pilotage."""
    import time as _t
    try:
        DEBUG.mkdir(parents=True, exist_ok=True)
        base = DEBUG / f"{_t.strftime('%Y%m%d_%H%M%S')}_{nom}"
        if DERNIER["img"] and Path(DERNIER["img"]).exists():
            shutil.copy(DERNIER["img"], str(base) + ".bmp")
        Path(str(base) + ".txt").write_text(json.dumps({"zone": DERNIER["zone"], "moteur": ETAT["moteur"],
                                                        "erreurs": ETAT["erreurs"], "lignes": DERNIER["lignes"]},
                                                       ensure_ascii=False, indent=1), encoding="utf-8")
        for f in sorted(DEBUG.glob("*"))[:-20]:
            f.unlink()
        return str(base)
    except Exception:  # noqa
        return None


def lire(x, y, w, h, k=3):
    """Texte de la zone d'écran : [{t, x, y}] en coordonnées écran."""
    res = _lire(x, y, w, h, k)
    DERNIER["lignes"], DERNIER["zone"] = res, [int(x), int(y), int(w), int(h), k]
    return res


def _lire(x, y, w, h, k=3):
    img = capture(int(x), int(y), int(w), int(h), k)
    DERNIER["img"] = str(img)
    res = _essayer(img, x, y, k)
    if res is not None:
        return res
    if installer_tesseract():
        return _tesseract(img, x, y, k)
    raise OcrIndisponible("aucun moteur de lecture d'écran : " + " ; ".join(f"{k}: {v}" for k, v in ETAT["erreurs"].items()))


def x_de(ligne, motif):
    """Abscisse du début du texte trouvé par le motif dans la ligne (et pas du début de la ligne)."""
    import re as _re
    m = _re.search(motif, ligne["t"], _re.I)
    mots = ligne.get("mots") or []
    if not m or not mots:
        return ligne["x"]
    pos = 0
    for mx, mt in mots:
        if pos + len(mt) >= m.start():
            return mx
        pos += len(mt) + 1
    return ligne["x"]


def verifier(log=print):
    """Au démarrage : teste la lecture d'écran et installe Tesseract si l'OCR de Windows ne marche pas."""
    try:
        img = capture(0, 0, 400, 120, 2)
        try:
            _windows(img, 0, 0, 2)
            ETAT["moteur"] = "windows"
            return "OCR Windows"
        except Exception as e:  # noqa
            ETAT["erreurs"]["windows"] = str(e)
            ETAT["sans_windows"] = "aucune langue OCR" in str(e) or isinstance(e, FileNotFoundError)
            log(f"OCR Windows indisponible ({str(e)[:120]}) : bascule sur Tesseract")
        if installer_tesseract(log):
            _tesseract(img, 0, 0, 2)
            ETAT["moteur"] = "tesseract"
            return "Tesseract"
    except Exception as e:  # noqa
        log(f"Lecture d'écran : vérification impossible ({e})")
    return None
