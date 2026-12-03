"""Empreintes de contenu des fichiers de la bibliothèque, pour retrouver un fichier proche même quand le numéro
de logiciel est inconnu ou différent (même base, autre version, autre préparateur).

Méthode (écrite pour MapGab) : on découpe l'image en fenêtres de 8 octets tous les 4 octets, on ignore le
remplissage (octets tous identiques), on hache chaque fenêtre et on garde les K plus petites valeurs
(« bottom-k »). La ressemblance de deux fichiers = part commune de leurs K plus petites valeurs réunies,
une estimation de la proportion de contenu partagé. Rapide : ~0,1 s par fichier de 2 Mo.

Le calcul de toute la bibliothèque se fait la nuit (23 h → 7 h) ou à la demande, reprend où il s'était
arrêté, se met en pause dès que tu travailles sur un fichier, et empêche Windows de se mettre en veille
pendant qu'il tourne."""
import ctypes
import sys
import threading
import time
from datetime import datetime

import numpy as np

from . import biblio

K = 256
_MUL = np.uint64(0x9E3779B97F4A7C15)
ETAT = {"en_cours": False, "faits": 0, "restants": None, "dernier": "", "stop": False}
_verrou = threading.Lock()


def empreinte(data: bytes) -> np.ndarray:
    """K plus petites valeurs de hachage des fenêtres de 8 octets (pas de 4), remplissage exclu."""
    n = len(data) // 8 * 8
    if n < 64:
        return np.zeros(0, np.uint64)
    b = np.frombuffer(data[:n], np.uint8)
    vues = []
    for dec in (0, 4):                                   # fenêtres de 8 octets tous les 4 octets
        w = np.frombuffer(b[dec:dec + (n - dec) // 8 * 8].tobytes(), np.uint64)
        vues.append(w)
    w = np.concatenate(vues)
    octet0 = (w & np.uint64(0xFF)) * np.uint64(0x0101010101010101)
    w = w[w != octet0]                                   # 00…00, FF…FF, AA…AA : remplissage
    if not len(w):
        return np.zeros(0, np.uint64)
    h = w * _MUL                                         # mélange (débordement voulu, modulo 2^64)
    h ^= h >> np.uint64(29)
    h *= np.uint64(0xBF58476D1CE4E5B9)
    h ^= h >> np.uint64(32)
    h = np.unique(h)
    return np.sort(h)[:K] if len(h) > K else h


def ressemblance(a: np.ndarray, b: np.ndarray) -> float:
    if not len(a) or not len(b):
        return 0.0
    u = np.union1d(a, b)[:K]                             # les K plus petites de la réunion
    commun = np.isin(u, a, assume_unique=True) & np.isin(u, b, assume_unique=True)
    return float(commun.sum()) / len(u)


def _table(db):
    db.execute("CREATE TABLE IF NOT EXISTS empreintes(id INTEGER PRIMARY KEY, taille INT, mh BLOB)")
    v = db.execute("SELECT valeur FROM meta WHERE cle='empreintes_v'").fetchone()
    if not v or v[0] != "2":          # v1 : lecture fautive, empreintes vides -> tout est refait
        db.execute("DELETE FROM empreintes")
        db.execute("INSERT OR REPLACE INTO meta VALUES('empreintes_v','2')")
    db.commit()


def a_faire(db):
    return db.execute("SELECT COUNT(*) FROM fichiers f LEFT JOIN empreintes e ON e.id=f.id "
                      "WHERE e.id IS NULL").fetchone()[0]


def _anti_veille(actif):
    """Empêche Windows de se mettre en veille pendant le calcul (rétabli à la fin)."""
    if sys.platform != "win32":
        return
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if actif else 0))
    except Exception:  # noqa
        pass


def calculer(log=print, tache=None, jusqu_a=None):
    """Calcule les empreintes manquantes. Reprend où il s'était arrêté. jusqu_a : heure (datetime) d'arrêt."""
    if not _verrou.acquire(blocking=False):
        return
    db = biblio._db()
    _table(db)
    ETAT.update(en_cours=True, faits=0, stop=False)
    _anti_veille(True)
    try:
        rows = db.execute("SELECT f.id, f.chemin FROM fichiers f LEFT JOIN empreintes e ON e.id=f.id "
                          "WHERE e.id IS NULL").fetchall()
        ETAT["restants"] = len(rows)
        log(f"Empreintes de contenu : {len(rows)} fichier(s) à traiter")
        t0 = time.time()
        for i, (fid, chemin) in enumerate(rows):
            if ETAT["stop"] or (jusqu_a and datetime.now() >= jusqu_a):
                break
            biblio._pause(tache, db)
            if tache:
                tache.verifier()
                tache.avance(plus=0, etape=f"{i}/{len(rows)} — {chemin[-60:]}")
            try:
                data = biblio.lire_image(chemin)[0]           # (image, base, format)
                mh = empreinte(data)
                db.execute("INSERT OR REPLACE INTO empreintes(id, taille, mh) VALUES(?,?,?)",
                           (fid, len(data), mh.tobytes()))
            except Exception:  # noqa — fichier illisible ou disque débranché : on note une empreinte vide
                db.execute("INSERT OR REPLACE INTO empreintes(id, taille, mh) VALUES(?,?,?)", (fid, 0, b""))
            ETAT["faits"] = i + 1
            ETAT["restants"] = len(rows) - i - 1
            ETAT["dernier"] = chemin
            if i % 200 == 199:
                db.commit()
                v = (i + 1) / max(1, time.time() - t0)
                log(f"Empreintes : {i + 1}/{len(rows)} ({v:.1f} fichiers/s, reste ~{(len(rows) - i) / v / 60:.0f} min)")
        db.commit()
        log(f"Empreintes de contenu : {ETAT['faits']} calculée(s), {a_faire(db)} restante(s)")
    finally:
        _anti_veille(False)
        ETAT["en_cours"] = False
        _verrou.release()


def proches(data: bytes, limite=10, exclure_chemin=None):
    """Fichiers de la bibliothèque qui partagent le plus de contenu avec celui-ci."""
    db = biblio._db()
    _table(db)
    a = empreinte(data)
    out = []
    for fid, taille, mh, chemin, sw, ecu in db.execute(
            "SELECT e.id, e.taille, e.mh, f.chemin, f.logiciel, f.ecu FROM empreintes e JOIN fichiers f ON f.id=e.id "
            "WHERE length(e.mh) > 0"):
        if exclure_chemin and chemin == exclure_chemin:
            continue
        r = ressemblance(a, np.frombuffer(mh, np.uint64))
        if r >= 0.30:
            out.append({"chemin": chemin, "logiciel": sw, "ecu": ecu, "ressemblance": round(r, 3),
                        "meme_taille": taille == len(data)})
    out.sort(key=lambda x: -x["ressemblance"])
    total = db.execute("SELECT COUNT(*) FROM empreintes").fetchone()[0]
    return {"fichiers": out[:limite], "empreintes": total, "restantes": a_faire(db)}


def veilleur(log=print, lancer_tache=None):
    """Toutes les 10 minutes : entre 23 h et 7 h, s'il reste des empreintes à faire, lance le calcul jusqu'à 7 h."""
    def boucle():
        while True:
            try:
                h = datetime.now()
                db = biblio._db()
                _table(db)
                n = a_faire(db)
                if n and not ETAT["en_cours"] and n <= 500 and not (h.hour >= 23 or h.hour < 7):
                    # quelques nouveaux fichiers dans la bibliothèque : tout de suite (quelques secondes)
                    (lancer_tache or (lambda f: f(None)))(lambda t: calculer(log, t))
                elif (h.hour >= 23 or h.hour < 7) and not ETAT["en_cours"]:
                    if n:
                        fin = h.replace(hour=7, minute=0, second=0, microsecond=0)
                        if h.hour >= 23:
                            from datetime import timedelta
                            fin += timedelta(days=1)
                        log("Nuit : calcul des empreintes de la bibliothèque (le PC ne se mettra pas en veille)")
                        (lancer_tache or (lambda f: f(None)))(lambda t: calculer(log, t, fin))
            except Exception as e:  # noqa
                log(f"Empreintes de nuit : {e}")
            time.sleep(600)
    threading.Thread(target=boucle, daemon=True).start()
