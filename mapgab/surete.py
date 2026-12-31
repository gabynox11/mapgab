"""Sûreté des données de MapGab : écritures qui ne peuvent pas vider un fichier, reprise des modifications non
enregistrées après un plantage, sauvegarde quotidienne de la mémoire sur un autre disque."""
import datetime as dt
import json
import os
import shutil
import sqlite3
import threading
import time
import zlib
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
MEMOIRE = ("bibliotheque", "profils", "communaute", "savoir", "fichiers")

# ------------------------------------------------------------------ écritures sûres
_ecrire_normal = Path.write_text


def _protege(p):
    """Fichiers de mémoire de MapGab uniquement (jamais les réglages des machines virtuelles ni les autres programmes)."""
    try:
        rel = Path(os.path.abspath(p)).relative_to(RACINE)
    except ValueError:
        return False
    return p.suffix.lower() in (".json", ".md", ".txt") and (rel.parts[0] in MEMOIRE or rel.name == ".maj_etat.json")


def ecrire(p, texte, *a, **k):
    """Écrit à côté, puis remplace d'un coup : en cas de coupure, l'ancien fichier reste entier."""
    p = Path(p)
    if not _protege(p):
        return _ecrire_normal(p, texte, *a, **k)
    tmp = p.with_name(f"{p.name}.{threading.get_ident()}.part")
    try:
        n = _ecrire_normal(tmp, texte, *a, **k)
        with open(tmp, "r+b") as f:
            os.fsync(f.fileno())
        for essai in range(5):
            try:
                os.replace(tmp, p)
                return n
            except PermissionError:                 # Windows : le fichier est en train d'être lu
                time.sleep(0.05 * (essai + 1))
        return _ecrire_normal(p, texte, *a, **k)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def activer():
    Path.write_text = ecrire


# ------------------------------------------------------------------ reprise des modifications non enregistrées
class Brouillon:
    """Copie, toutes les 2 secondes au plus, les modifications pas encore enregistrées. Au démarrage suivant, MapGab propose
    de les reprendre : il ne rouvre rien tout seul."""

    def __init__(self, S, dossier=None):
        self.S, self.d = S, Path(dossier or RACINE / "bibliotheque" / "brouillon")
        self.vu = self.ecrit = None

    def _lire(self, nom):
        """(infos, carto modifiée) si le brouillon est complet et intact, sinon None."""
        try:
            i = json.loads((self.d / f"{nom}.json").read_text(encoding="utf-8"))
            b = (self.d / i["donnees"]).read_bytes()
            return (i, b) if zlib.crc32(b) == i["crc"] and i["journal"] else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _oter(self, nom):
        for f in self.d.glob(f"{nom}*"):
            try:
                f.unlink()
            except OSError:
                pass

    def demarrer(self):
        """Ce que la dernière séance a laissé est mis en attente ; les restes illisibles sont jetés."""
        self.d.mkdir(parents=True, exist_ok=True)
        x = self._lire("encours")
        if x:
            self._poser("attente", *x)
        self._oter("encours")

    def _poser(self, nom, i, b):
        i = {**i, "crc": zlib.crc32(b), "donnees": f"{nom}_{zlib.crc32(b):08x}.bin"}
        (self.d / i["donnees"]).write_bytes(b)                  # les données d'abord, la fiche ensuite
        ecrire(self.d / f"{nom}.json", json.dumps(i, ensure_ascii=False,
                                                        default=lambda x: x.item() if hasattr(x, "item") else str(x)), encoding="utf-8")
        for f in self.d.glob(f"{nom}_*.bin"):
            if f.name != i["donnees"]:
                try:
                    f.unlink()
                except OSError:
                    pass

    def tour(self):
        """Un passage : écrit seulement si quelque chose a changé et que la modification est finie."""
        S = self.S
        with S.verrou:
            if S.base is None:
                return
            if len(S.journal) <= S.n_enregistre:
                if self.ecrit is not None:
                    self._oter("encours")
                self.vu = self.ecrit = None
                return
            b, j = bytes(S.travail), list(S.journal)
            i = {"nom": S.nom, "base": zlib.crc32(S.base), "journal": j, "n_enregistre": S.n_enregistre,
                 "stage": S.stage_applique, "n_stage": S.n_stage, "date": dt.datetime.now().strftime("%d/%m/%Y %H:%M")}
        sig = (i["nom"], zlib.crc32(b), len(j))
        if sig != self.vu:                                       # encore en train de changer : au prochain passage
            self.vu = sig
            return
        if sig != self.ecrit:
            self._poser("encours", i, b)
            self.ecrit = sig

    def garder(self):
        """La carto va être retirée de l'écran : ses modifications non enregistrées attendent dans l'onglet Fichier. Vrai s'il y en a."""
        S = self.S
        with S.verrou:
            if S.base is None or not S.journal or len(S.journal) <= S.n_enregistre:
                return False
            if self.attente():
                raise ValueError("Des modifications d'une autre carto attendent déjà dans l'onglet Fichier : reprends-les ou oublie-les, "
                                 "ou bien enregistre celles-ci d'abord")
            self._poser("attente", {"nom": S.nom, "base": zlib.crc32(S.base), "journal": list(S.journal), "n_enregistre": S.n_enregistre,
                                    "stage": S.stage_applique, "n_stage": S.n_stage,
                                    "date": dt.datetime.now().strftime("%d/%m/%Y %H:%M")}, bytes(S.travail))
            self._oter("encours")
            self.vu = self.ecrit = None
        return True

    def boucle(self):
        while True:
            time.sleep(1)
            try:
                self.tour()
            except Exception as e:  # noqa — jamais bloquant
                print("copie de secours des modifications :", e)
                time.sleep(20)

    def attente(self):
        x = self._lire("attente")
        return {"nom": x[0]["nom"], "date": x[0]["date"], "modifs": len(x[0]["journal"])} if x else None

    def oublier(self):
        self._oter("attente")

    def reprendre(self):
        """À appeler quand le fichier d'origine vient d'être rouvert. Lève ValueError si ce n'est plus le même fichier."""
        x = self._lire("attente")
        if not x:
            raise ValueError("Plus rien à reprendre")
        i, b = x
        S = self.S
        with S.verrou:
            if S.nom != i["nom"] or zlib.crc32(S.base) != i["base"] or len(b) != len(S.base):
                raise ValueError("Le fichier d'origine a changé depuis : les modifications ne peuvent pas être reprises dessus")
            S.travail, S.journal, S.n_enregistre = bytearray(b), list(i["journal"]), i["n_enregistre"]
            S.stage_applique, S.n_stage = i["stage"], i["n_stage"]
        self.oublier()
        return len(i["journal"])


# ------------------------------------------------------------------ sauvegarde quotidienne sur un autre disque
NOM = "MapGab_sauvegardes"
A_COPIER = ("bibliotheque", "profils", "fichiers", "logs", "logs_Delphi", "logs_MultiECUScan", "logs_importes")
IGNORER = {"voix_cache", "debug", "drivers ecm", "brouillon", "__pycache__"}
GARDER = 3
COMPLETE = "COMPLETE.txt"


def _disque():
    """Le disque qui a le plus de place, autre que celui de MapGab et celui de Windows. None s'il n'y en a pas."""
    from .catalogue import lecteurs
    exclus = {RACINE.anchor.upper(), (os.environ.get("SystemDrive", "C:") + "\\").upper()}
    libres = []
    for l in lecteurs():
        if l.upper() in exclus:
            continue
        try:
            libres.append((shutil.disk_usage(l).free, l))
        except OSError:
            continue
    return Path(max(libres)[1]) if libres else None


def sauvegardes(racine):
    """Sauvegardes complètes, la plus récente en premier."""
    try:
        return sorted((d for d in (Path(racine) / NOM).iterdir() if (d / COMPLETE).exists()), key=lambda d: d.name, reverse=True)
    except OSError:
        return []


def _fichiers():
    for n in A_COPIER:
        d = RACINE / n
        for dossier, sous, noms in os.walk(d):
            sous[:] = [s for s in sous if s not in IGNORER]
            for f in noms:
                p = Path(dossier) / f
                if not f.startswith("index.db") and not f.endswith(".part"):
                    yield p


def _copier_base(src, dst):
    """Copie fidèle de la base même pendant que MapGab s'en sert, par petits morceaux pour ne pas le ralentir."""
    a, b = sqlite3.connect(src, timeout=60), sqlite3.connect(dst)
    try:
        a.backup(b, pages=4000, sleep=0.01)
        b.execute("PRAGMA journal_mode=DELETE")
        if b.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("copie de la base incomplète")
    finally:
        a.close()
        b.close()


def sauvegarder(racine=None, log=print):
    """Sauvegarde du jour. Rend le dossier créé, ou None (déjà faite, pas de disque, pas de place)."""
    racine = Path(racine) if racine else _disque()
    if racine is None:
        return None
    dest = racine / NOM / dt.date.today().isoformat()
    if (dest / COMPLETE).exists():
        return None
    liste = list(_fichiers())
    base = RACINE / "bibliotheque" / "index.db"
    total = sum(p.stat().st_size for p in [*liste, base] if p.exists())
    if shutil.disk_usage(racine).free < total * 1.2 + 500e6:
        log(f"Sauvegarde de MapGab : pas assez de place sur {racine} ({total / 1e9:.1f} Go nécessaires)")
        return None
    t0 = time.time()
    if dest.exists():
        shutil.rmtree(dest)                                       # essai interrompu : on recommence proprement
    dest.mkdir(parents=True)
    for p in liste:
        c = dest / p.relative_to(RACINE)
        c.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(p, c)
        except FileNotFoundError:                                 # effacé entre-temps
            continue
    if base.exists():
        (dest / "bibliotheque").mkdir(exist_ok=True)
        _copier_base(base, dest / "bibliotheque" / "index.db")
    _ecrire_normal(dest / COMPLETE, f"Sauvegarde automatique de MapGab du {dt.datetime.now():%d/%m/%Y %H:%M}\n"
                   "Pour revenir en arrière : ferme MapGab, puis recopie ces dossiers dans le dossier de MapGab.\n", encoding="utf-8")
    for vieux in sauvegardes(racine)[GARDER:]:
        shutil.rmtree(vieux, ignore_errors=True)
    log(f"Sauvegarde de MapGab faite sur {racine} : {total / 1e6:.0f} Mo en {time.time() - t0:.0f} s ({GARDER} jours gardés)")
    return dest


def restaurer_base(base, racine=None):
    """Base illisible : elle est mise de côté et la dernière sauvegarde la remplace. Rend la sauvegarde utilisée, ou None."""
    base, racine = Path(base), racine or _disque()
    for s in sauvegardes(racine) if racine else []:
        f = s / "bibliotheque" / "index.db"
        if not f.exists():
            continue
        tmp = base.with_name("index_reprise.part")
        shutil.copy2(f, tmp)
        for suffixe in ("-wal", "-shm"):
            try:
                Path(str(base) + suffixe).unlink()
            except FileNotFoundError:
                pass
        os.replace(base, base.with_name(f"index_abimee_{dt.datetime.now():%Y%m%d_%H%M%S}.db"))
        os.replace(tmp, base)
        return s
    return None


def veilleur(log, occupe):
    """Une sauvegarde par jour, 10 minutes après le démarrage, jamais pendant un travail ou un log."""
    def boucle():
        time.sleep(600)
        while True:
            try:
                if not occupe():
                    sauvegarder(log=log)
            except Exception as e:  # noqa — jamais bloquant
                log(f"Sauvegarde de MapGab impossible : {e}")
            time.sleep(1800)
    threading.Thread(target=boucle, daemon=True).start()
