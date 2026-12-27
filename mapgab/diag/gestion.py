import re
"""Gestionnaire du diagnostic : connexion, acquisition en direct, enregistrement des logs (CSV), défauts."""
import csv
import datetime as dt
import threading
import time
from collections import deque
from pathlib import Path
from .elm import Elm, ErreurElm, lister_ports
from .protocoles import SessionObd2, SessionKwp, ElmDemo, BaseDefauts, regrouper, charger_ecus, scanner_modules
from . import garde

LOGS = Path(__file__).resolve().parent.parent.parent / "logs"
# Dossiers où déposer les logs faits avec d'autres logiciels : MapGab les trouve tout seul
LOGS_EXTERNES = {"Delphi": LOGS.parent / "logs_Delphi", "MultiECUScan": LOGS.parent / "logs_MultiECUScan"}
EXT_LOGS = (".csv", ".txt", ".tsv", ".log")
for _d in (LOGS, *LOGS_EXTERNES.values()):
    try:
        _d.mkdir(exist_ok=True)
    except OSError:
        pass


def chemin_log(nom):
    """Retrouve un log par son nom dans logs, logs_Delphi ou logs_MultiECUScan."""
    n = Path(str(nom)).name
    for d in (LOGS, *LOGS_EXTERNES.values()):
        if (d / n).exists():
            return d / n
    return LOGS / n


class Diagnostic:
    def __init__(self, log):
        self.log = log
        self.constructeur = None
        self.apres_connexion = None     # rappels posés par le serveur (log de reconnaissance)
        self.apres_log = None
        self.elm = None
        self.session = None
        self.mode = None
        self.canaux_dispo = []
        self.actifs = []
        self.live = deque(maxlen=3000)          # (t, {canal: valeur})
        self.dernier = {}
        self.thread = None
        self.stop = threading.Event()
        self.fichier = None
        self.ecriv = None
        self.t0 = None
        self.cadence = 0.0
        self.base_defauts = BaseDefauts()
        self.ident = {}
        LOGS.mkdir(exist_ok=True)

    # ---------------- connexion ----------------
    def ecus(self):
        return [{"id": e["id"], "nom": e["nom"], "vehicules": e.get("vehicules", "")} for e in charger_ecus()]

    def connecter(self, port, mode, ecu_id=None, constructeur=True, depot=None):
        self.deconnecter()
        self.elm = ElmDemo() if mode == "demo" else Elm(port, log=self.log)
        if mode != "demo":
            self.elm.ouvrir()
        if mode in ("fiat",) or (mode == "demo" and ecu_id):
            ecu = next((e for e in charger_ecus() if e["id"] == ecu_id), None) or charger_ecus()[0]
            self.session = SessionKwp(self.elm, self.log, ecu)
        else:
            self.session = SessionObd2(self.elm, self.log)
        try:
            self.session.demarrer()
        except ErreurElm as e:
            self.log(f"Le véhicule ne répond pas : {e}")
            if mode != "demo":
                self.deconnecter()
            raise
        self.mode = mode
        self.constructeur = None
        if mode == "obd" and constructeur:
            self._constructeur(depot)
        self.canaux_dispo = self.session.canaux()
        self.ident = self.session.identification()
        self.actifs = [c["id"] for c in self.canaux_dispo[:12]]
        self.log(f"Connecté ({self.session.nom}) : {len(self.canaux_dispo)} paramètres disponibles")
        if self.apres_connexion:
            try:
                self.apres_connexion()
            except Exception as e:  # noqa
                self.log(f"Préparation du log de reconnaissance impossible : {e}")
        self.demarrer_live()
        return self.etat()

    def _constructeur(self, depot=None):
        from . import constructeur as CST
        from .. import progression as PG
        base = getattr(self.session, "base", self.session)
        with PG.Tache("Protocole constructeur : recherche et test", type_="recherche") as t:
            sc = CST.preparer(base, log=t.journal(self.log, plus=0),
                              prog=lambda i, n: t.avance(fait=i, total=n, etape=f"test du paramètre {i}/{n}"), depot_force=depot)
        if sc:
            self.session = sc
            self.constructeur = {"depot": sc.depot, "marque": sc.marque, "annee": sc.annee,
                                 "parametres": sum(len(c["signaux"]) for c in sc.cmds)}
        else:
            self.session = base
            vin = (base.identification() or {}).get("VIN", "")
            m, a, _ = CST.marque_annee(vin)
            self.constructeur = {"depot": None, "marque": m, "annee": a, "parametres": 0}

    def changer_constructeur(self, depot):
        """Réessaie avec un autre jeu OBDb (modèle choisi à la main), ou générique si depot vide."""
        if not self.session or self.mode != "obd":
            raise ErreurElm("Connecte-toi d'abord en OBD standard")
        was = self.thread is not None
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)
        self.thread = None
        if depot:
            self._constructeur(depot)
        else:
            self.session = getattr(self.session, "base", self.session)
            self.constructeur = {**(self.constructeur or {}), "depot": None, "parametres": 0}
        self.canaux_dispo = self.session.canaux()
        self.actifs = [c["id"] for c in self.canaux_dispo[:12]]
        if self.apres_connexion:
            try:
                self.apres_connexion()
            except Exception:  # noqa
                pass
        if was:
            self.demarrer_live()
        return self.etat()

    def deconnecter(self):
        self.arreter_log()
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)
        self.thread = None
        if self.elm:
            try:
                self.elm.fermer()
            except Exception:  # noqa
                pass
        self.elm = self.session = None
        self.mode = None

    def etat(self):
        return {"connecte": self.session is not None, "mode": self.mode, "session": self.session.nom if self.session else "",
                "constructeur": getattr(self, "constructeur", None),
                "interface": getattr(self.elm, "version", ""), "protocole": getattr(self.elm, "protocole", ""),
                "canaux": self.canaux_dispo, "actifs": self.actifs, "ident": self.ident,
                "enregistrement": self.fichier.name if self.fichier else None, "cadence": round(self.cadence, 1)}

    # ---------------- direct ----------------
    def demarrer_live(self):
        self.stop.clear()
        self.thread = threading.Thread(target=self._boucle, daemon=True)
        self.thread.start()

    def _boucle(self):
        n, t_c = 0, time.time()
        while not self.stop.is_set() and self.session:
            ids = list(self.actifs)
            if not ids:
                time.sleep(0.2); continue
            try:
                v = self.session.lire(ids)
            except Exception as e:  # noqa
                self.log(f"Lecture interrompue : {e}")
                time.sleep(1); continue
            t = time.time()
            if v:
                self.dernier.update(v)
                self.live.append((t, v))
                if self.ecriv:
                    self.ecriv.writerow([f"{t - self.t0:.2f}"] + [v.get(c, "") for c in self.cols])
                n += 1
            if t - t_c > 2:
                self.cadence, n, t_c = n / (t - t_c), 0, t
            if self.mode == "demo":
                time.sleep(0.15)

    def lecture(self, depuis=0.0):
        pts = [(t, v) for t, v in list(self.live) if t > depuis]
        return {"maintenant": time.time(), "dernier": self.dernier, "points": pts[-400:], "cadence": round(self.cadence, 1),
                "enregistrement": self.fichier.name if self.fichier else None}

    def choisir(self, ids):
        valides = {c["id"] for c in self.canaux_dispo}
        self.actifs = [i for i in ids if i in valides]
        return self.actifs

    # ---------------- logs ----------------
    def demarrer_log(self, nom=""):
        if not self.session:
            raise ErreurElm("Pas de connexion")
        self.arreter_log()
        nom = "".join(ch for ch in nom if ch.isalnum() or ch in "-_ ").strip() or "log"
        p = LOGS / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{nom}.csv"
        self.cols = list(self.actifs)
        noms = {c["id"]: f"{c['nom']} ({c['unite']})" for c in self.canaux_dispo}
        self.fichier = open(p, "w", newline="", encoding="utf-8-sig")
        self.ecriv = csv.writer(self.fichier, delimiter=";")
        self.ecriv.writerow(["Temps (s)"] + [noms.get(c, c) for c in self.cols])
        self.t0 = time.time()
        self.log(f"Enregistrement démarré : {p.name}")
        return p.name

    def arreter_log(self):
        if self.fichier:
            nom = self.fichier.name
            self.fichier.close()
            self.fichier, self.ecriv = None, None
            self.log(f"Enregistrement terminé : {Path(nom).name}")
            if self.apres_log:
                threading.Thread(target=self.apres_log, args=(Path(nom).name,), daemon=True).start()

    # ---------------- défauts ----------------
    def marque(self):
        """Marque de la voiture branchée : numéro de châssis lu, sinon le mode de connexion."""
        from .constructeur import marque_annee
        try:
            m = marque_annee((self.ident or {}).get("VIN"))[0]
        except Exception:  # noqa — numéro illisible
            m = None
        return m or ("FIAT" if self.mode == "fiat" else "")

    def defauts(self, marque="", essence=False):
        """Codes lus et leur fiche. « marque » choisie par l'utilisateur, sinon reconnue toute seule."""
        if not self.session:
            raise ErreurElm("Pas de connexion")
        lst, m = regrouper(self.session.defauts()), marque or self.marque()
        for d in lst:
            d.update(self.base_defauts.piste(self.base_defauts.fiche(d["code"], m, essence), [x["code"] for x in lst], essence=essence))
        self.log(f"Lecture des défauts : {len(lst)} code(s)")
        return lst

    def effacer(self):
        if not self.session:
            raise ErreurElm("Pas de connexion")
        ok = self.session.effacer()
        self.log("Défauts effacés" if ok else "Effacement non confirmé par le calculateur")
        return ok


    # ---------------- modules (K-line) ----------------
    def _pause_live(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=5)
        self.thread = None

    def _reprendre(self):
        try:
            self.session.demarrer()
        except ErreurElm as e:
            self.log(f"Reprise de la session principale impossible : {e}")
        self.demarrer_live()

    def scanner(self):
        if not self.elm:
            raise ErreurElm("Pas de connexion")
        self.arreter_log()
        self._pause_live()
        self.log("Scan des modules K-line (moteur, ABS, airbag, boîte, xénon)… environ 1 minute")
        ecu = getattr(self.session, "ecu", None) or charger_ecus()[0]
        try:
            res = scanner_modules(self.elm, self.log, ecu, avance=lambda t: None)
            for m in res:
                for d in m["defauts"]:
                    d.update(self.base_defauts.fiche(d["code"], self.marque() or "FIAT"))
            self.modules = res
            self.log(f"Scan terminé : {len(res)} module(s) ont répondu")
            return res
        finally:
            self._reprendre()

    def effacer_module(self, adresse):
        if not self.elm:
            raise ErreurElm("Pas de connexion")
        self._pause_live()
        ecu = getattr(self.session, "ecu", None) or charger_ecus()[0]
        try:
            s = SessionKwp(self.elm, self.log, ecu, adresse=adresse)
            if not s.ouvrir(attente_session=not isinstance(self.elm, ElmDemo)):
                raise ErreurElm(f"Module 0x{adresse} injoignable")
            ok = s.effacer()
            self.log(f"Module 0x{adresse} : " + ("défauts effacés" if ok else "effacement non confirmé"))
            return ok
        finally:
            self._reprendre()


# ---------------- lecture d'un log (MapGab, AlfaLog, ObdLog, MultiECUScan…) ----------------
def _temps(v):
    """« 12.5 », « 12,5 », « 00:01:02.350 » ou « 01:02,350 » -> secondes."""
    v = v.strip().strip('"').replace(",", ".")
    if ":" in v:
        try:
            t = 0.0
            for x in v.split(":"):
                t = t * 60 + float(x)
            return t
        except ValueError:
            return None
    try:
        return float(v)
    except ValueError:
        return None


def lire_log(chemin):
    """CSV séparé par ; , ou tabulation (MapGab, AlfaLog, ObdLog, MultiECUScan, AlfaOBD…). Saute les lignes d'en-tête
    d'export (véhicule, date…), lit le temps en secondes ou en hh:mm:ss.ms, et renvoie {colonnes, donnees}
    avec le temps (en s depuis le début) en 1re colonne."""
    texte = Path(chemin).read_text(encoding="utf-8-sig", errors="ignore")
    if "\x00" in texte[:200]:                                  # export UTF-16 (certains logiciels Windows)
        texte = Path(chemin).read_text(encoding="utf-16", errors="ignore")
    lignes = [l for l in texte.splitlines() if l.strip()]
    if not lignes:
        return {"colonnes": [], "donnees": []}
    sep = max([";", "\t", ","], key=lambda c: sum(l.count(c) for l in lignes[:40]))
    n = max(l.count(sep) for l in lignes[:60])
    # l'en-tête = première ligne qui a toutes les colonnes et qui est suivie de lignes surtout numériques
    def num(l):
        parts = l.split(sep)
        return sum(_temps(x) is not None for x in parts) >= max(2, len(parts) * 0.6)
    h = next((k for k, l in enumerate(lignes[:-1]) if l.count(sep) >= n * 0.8 and not num(l) and num(lignes[k + 1])), 0)
    entete = [c.strip().strip('"') for c in lignes[h].split(sep)]
    cols = [[] for _ in entete]
    for l in lignes[h + 1:]:
        parts = l.split(sep)
        if len(parts) < 2:
            continue
        for k in range(len(entete)):
            cols[k].append(_temps(parts[k]) if k < len(parts) else None)
    if not cols or not cols[0]:
        return {"colonnes": [], "donnees": []}
    t = cols[0]
    est_temps = re.search(r"(?i)temps|time|^t\b|zeit|tempo|\bs\b|sec", entete[0] or "") or all(
        a is not None and b is not None and b >= a for a, b in zip(t[:50], t[1:51]))
    if est_temps and t[0] is not None:
        t0 = t[0]
        cols[0] = [None if x is None else round(x - t0, 3) for x in t]
        entete[0] = "Temps (s)"
    else:                                                     # pas de colonne de temps : index des mesures
        entete.insert(0, "Temps (mesure n°)")
        cols.insert(0, [float(k) for k in range(len(cols[0]))])
    garder = [0] + [k for k, c in enumerate(cols) if k and sum(x is not None for x in c) > len(c) * 0.5]
    return {"colonnes": [entete[k] for k in garder], "donnees": [cols[k] for k in garder]}


def lister_logs():
    fichiers = [(p, "MapGab") for p in LOGS.glob("*.csv")]
    for src, d in LOGS_EXTERNES.items():
        fichiers += [(p, src) for p in d.rglob("*") if p.is_file() and p.suffix.lower() in EXT_LOGS
                     and not p.name.upper().startswith("LISEZMOI")]
    return [{"nom": p.name, "source": src, "taille": p.stat().st_size,
             "date": dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m %H:%M")}
            for p, src in sorted(fichiers, key=lambda x: -x[0].stat().st_mtime)]
