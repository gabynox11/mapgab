import re
"""Gestionnaire du diagnostic : connexion, acquisition en direct, enregistrement des logs (CSV), défauts."""
import contextlib
import csv
import datetime as dt
import json
import threading
import time
from collections import deque
from pathlib import Path
from .elm import Elm, EnPause, ErreurElm, lister_ports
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


# ce que la dernière connexion a appris (protocole, modules présents) : la suivante va droit au but
LIAISON = LOGS.parent / "bibliotheque" / "liaison.json"


def liaison():
    try:
        d = json.loads(LIAISON.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def noter_liaison(**k):
    d = {**liaison(), **k}
    try:
        LIAISON.parent.mkdir(parents=True, exist_ok=True)
        LIAISON.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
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
        self.modules = []
        self.bus = threading.RLock()            # un tour de lecture du direct = un bloc
        self.tour = threading.RLock()           # une seule opération prioritaire à la fois
        LOGS.mkdir(exist_ok=True)

    @contextlib.contextmanager
    def prioritaire(self):
        """Lecture ou effacement des défauts : le direct se met en pause tout de suite, puis reprend."""
        with self.tour:
            elm = self.elm
            if elm is None:
                raise ErreurElm("Pas de connexion")
            elm.reserve = threading.get_ident()
            try:
                with self.bus:
                    yield elm
            finally:
                elm.reserve = None

    # ---------------- connexion ----------------
    def ecus(self):
        return [{"id": e["id"], "nom": e["nom"], "vehicules": e.get("vehicules", "")} for e in charger_ecus()]

    def connecter(self, port, mode, ecu_id=None, constructeur=True, depot=None, rapide=False, bref=False, tenir=False):
        """rapide : va droit aux défauts (protocole de la dernière fois, sans recherche du protocole constructeur ni préparation des logs).
        bref : un seul essai en mode Fiat. tenir : l'interface reste ouverte si la voiture ne répond pas, et sert à l'essai suivant."""
        if tenir and self.elm is not None:
            self.elm.preparer()
        else:
            self.deconnecter()
            self.elm = ElmDemo() if mode == "demo" else Elm(port, log=self.log)
            if mode != "demo":
                try:
                    self.elm.ouvrir()
                except ErreurElm:
                    self.deconnecter()
                    raise
        if mode in ("fiat",) or (mode == "demo" and ecu_id):
            ecu = next((e for e in charger_ecus() if e["id"] == ecu_id), None) or charger_ecus()[0]
            self.session = SessionKwp(self.elm, self.log, ecu)
        else:
            self.session = SessionObd2(self.elm, self.log)
        memo = liaison()
        try:
            if isinstance(self.session, SessionKwp):
                self.session.demarrer(proto=memo.get("kwp", {}).get(self.session.adr, 0), bref=bref)
            else:
                self.session.demarrer(proto=memo.get("obd", ""))
        except ErreurElm as e:
            self.log(f"Le véhicule ne répond pas : {e}")
            if tenir:
                self.session = self.mode = None # l'interface répond : une autre façon de parler à la voiture va être essayée
            elif mode != "demo":
                self.deconnecter()
            raise
        self.mode = mode
        if mode == "obd":
            noter_liaison(obd=str(self.elm.protocole).strip()[-1:].upper())
        elif mode == "fiat":
            noter_liaison(kwp={**memo.get("kwp", {}), self.session.adr: self.session.proto})
        self.constructeur, self.modules = None, []
        self.dernier = {}
        if rapide:
            self.canaux_dispo, self.actifs, self.ident = self.session.canaux(), [], {}
            return self.etat()                  # le direct démarre après la lecture des défauts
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

    def connecter_auto(self, port, mode="obd", ecu_id=None, marque="", **k):
        """Trouve seul comment parler à la voiture et rend le mode qui a répondu. Ordre : la marque choisie, sinon le mode de
        la dernière fois, puis l'autre."""
        fiat = marque == "FIAT" or (not marque and mode == "fiat")
        vite = bool(k.get("rapide"))
        if fiat:                                # d'abord un seul essai Fiat : une autre voiture ne fait pas attendre
            suite = [("fiat", True), ("obd", False), ("fiat", False)] if vite else [("fiat", False), ("obd", False)]
        else:
            suite = [("obd", False)] + ([] if marque else [("fiat", False)])
        self.deconnecter()
        for i, (m, bref) in enumerate(suite):
            try:
                self.connecter(port, m, ecu_id, bref=bref, tenir=True, **k)
            except ErreurElm:
                if self.elm is None:            # l'interface elle-même ne répond pas
                    raise
                continue
            if vite and fiat and m == "obd" and str(self.elm.protocole).strip()[-1:] in ("3", "4", "5"):
                try:                            # voiture en ligne K : peut-être une Fiat encore occupée par une ancienne session
                    self.connecter(port, "fiat", ecu_id, tenir=True, **k)
                    return "fiat"
                except ErreurElm:
                    self.connecter(port, "obd", ecu_id, tenir=True, **k)
            return m
        self.deconnecter()
        raise ErreurElm("La voiture ne répond pas : vérifie que la prise est bien enfoncée et le contact mis, puis réessaie")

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
                if self.session and self.mode == "fiat":
                    self.session.fermer()       # fin de communication propre : la prochaine connexion n'attend pas
            except Exception:  # noqa
                pass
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
    PATIENCE_PORT, PATIENCE_VOITURE = 10, 60             # secondes sans réponse avant de se déconnecter tout seul

    def demarrer_live(self):
        self.stop.clear()
        self.thread = threading.Thread(target=self._boucle, daemon=True)
        self.thread.start()

    def _boucle(self):
        n, t_c, coupe = 0, time.time(), None              # coupe : début de la panne en cours
        while not self.stop.is_set() and self.session:
            ids = list(self.actifs)
            if not ids:
                time.sleep(0.2); continue
            if self.elm is not None and self.elm.reserve:       # défauts en cours de lecture ou d'effacement
                time.sleep(0.02); continue
            try:
                with self.bus:
                    v = self.session.lire(ids)
                if self.elm is not None and self.elm.reserve:   # tour coupé au milieu : mesure incomplète, non gardée
                    continue
            except EnPause:
                continue
            except Exception as e:  # noqa
                if self.stop.is_set():                          # déconnexion demandée pendant la lecture
                    break
                t = time.time()
                if coupe is None:                               # dit une seule fois, pas à chaque essai
                    coupe = t
                    self.log(f"Lecture interrompue : {e}. Nouvel essai en cours…")
                # interface disparue : 10 s ; voiture muette (contact coupé) : 60 s. Au-delà, plus rien à lire.
                elif t - coupe > (self.PATIENCE_VOITURE if isinstance(e, ErreurElm) and self.elm and self.elm.ouvert else self.PATIENCE_PORT):
                    self.log("Plus de réponse : interface débranchée ou contact coupé. MapGab s'est déconnecté tout seul ; "
                             "rebranche et relance quand tu veux.")
                    self.stop.set()
                    threading.Thread(target=self.deconnecter, daemon=True).start()      # hors de cette boucle : elle doit finir
                    break
                time.sleep(1); continue
            t = time.time()
            if v and coupe is not None:
                coupe = None
                self.log("Lecture reprise")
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
        return {"connecte": self.session is not None, "maintenant": time.time(), "dernier": self.dernier, "points": pts[-400:], "cadence": round(self.cadence, 1),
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
            try:                                     # log fait par MapGab : signé (il servira de certificat)
                from ..certificat import signer
                signer(nom, self.mode, self.cols, self.ident)
            except Exception as e:  # noqa — jamais bloquant
                self.log(f"Log non signé : {e}")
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
        with self.prioritaire():
            lst = regrouper(self.session.defauts())
            if not self.ident:                      # le numéro de châssis donne la marque et la voiture (historique)
                self.ident = self.session.identification()
        m = marque or self.marque()
        for d in lst:
            d.update(self.base_defauts.piste(self.base_defauts.fiche(d["code"], m, essence), [x["code"] for x in lst], essence=essence))
        self.log(f"Lecture des défauts : {len(lst)} code(s)")
        return lst

    def effacer(self):
        if not self.session:
            raise ErreurElm("Pas de connexion")
        with self.prioritaire():
            ok = self.session.effacer()
            self.refus = getattr(getattr(self.session, "base", self.session), "refus", "")
        self.log("Défauts effacés" if ok else "Effacement non confirmé par le calculateur" + (f" ({self.refus})" if self.refus else ""))
        return ok

    def rapide(self, port="", mode="obd", ecu_id=None, marque="", essence=False, auto=False):
        """Un seul geste : connexion si besoin, lecture des défauts, puis le direct en arrière-plan.
        auto : le mode n'est qu'une première idée, l'autre est essayé si la voiture ne répond pas."""
        t0, neuf = time.time(), self.session is None
        if neuf:
            if auto and mode != "demo":
                self.connecter_auto(port, mode, ecu_id, marque, constructeur=False, rapide=True)
            else:
                self.connecter(port, mode, ecu_id, constructeur=False, rapide=True)
        t1 = time.time()
        try:
            l = self.defauts(marque, essence)
        finally:
            if neuf and self.session is not None:
                self.actifs = [c["id"] for c in self.canaux_dispo[:12]]
                self.demarrer_live()
        t2 = time.time()
        self.log(f"Diagnostic rapide : {len(l)} code(s), connexion {t1 - t0:.1f} s, lecture {t2 - t1:.1f} s")
        return l, {"connexion": round(t1 - t0, 1), "lecture": round(t2 - t1, 1), "total": round(t2 - t0, 1)}

    def effacer_et_verifier(self, marque="", essence=False):
        """Efface puis relit aussitôt : ce qui revient est un défaut présent."""
        t0 = time.time()
        ok = self.effacer()
        if ok:
            time.sleep(0.3)                     # le temps que le calculateur vide sa mémoire
        l = self.defauts(marque, essence)
        return {"ok": ok, "refus": getattr(self, "refus", ""), "restants": l, "temps": round(time.time() - t0, 1)}

    # ---------------- modules (K-line) ----------------
    def _pause_live(self):
        self.stop.set()
        if self.elm is not None:
            self.elm.reserve = threading.get_ident()        # coupe le tour de lecture en cours
        if self.thread:
            self.thread.join(timeout=5)
        self.thread = None
        if isinstance(self.session, SessionKwp):
            self.session.fermer()

    def _reprendre(self):
        if self.elm is not None:
            self.elm.reserve = None
        try:
            if isinstance(self.session, SessionKwp):
                self.session.demarrer(proto=getattr(self.session, "proto", 0))
            else:
                self.session.demarrer(proto=str(self.elm.protocole).strip()[-1:].upper())
        except ErreurElm as e:
            self.log(f"Reprise de la session principale impossible : {e}")
        self.demarrer_live()

    def scanner(self, complet=False):
        """Modules connus d'abord. Sans « complet », un nouveau scan ne revoit que ceux qui avaient répondu."""
        if not self.elm:
            raise ErreurElm("Pas de connexion")
        self.arreter_log()
        connus = liaison().get("modules", {})
        complet = complet or not connus
        self._pause_live()
        self.log("Scan des modules K-line (moteur, ABS, airbag, boîte, xénon)… environ 1 minute la première fois" if complet
                 else f"Lecture des {len(connus)} module(s) déjà connus")
        ecu = getattr(self.session, "ecu", None) or charger_ecus()[0]
        try:
            res = scanner_modules(self.elm, self.log, ecu, avance=lambda t: None, connus=connus, complet=complet)
            if not res and not complet:         # autre voiture : on reprend tout
                res = scanner_modules(self.elm, self.log, ecu, avance=lambda t: None)
            if res and self.mode != "demo":
                noter_liaison(modules={m["adresse"]: m["protocole"] for m in res})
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
            r = self._effacer_un(ecu, adresse)
            self.dernier_effacement = {**r, "nom": next((m["nom"] for m in self.modules if m["adresse"] == adresse), "0x" + adresse)}
            return r["ok"]
        finally:
            self._reprendre()

    def _effacer_un(self, ecu, adresse):
        s = SessionKwp(self.elm, self.log, ecu, adresse=adresse)
        connu = next((m.get("protocole", 0) for m in self.modules if m["adresse"] == adresse), 0) or liaison().get("modules", {}).get(adresse, 0)
        if not s.ouvrir(attente_session=not isinstance(self.elm, ElmDemo), proto=connu):
            raise ErreurElm(f"Module 0x{adresse} injoignable")
        ok = s.effacer()
        if ok:
            time.sleep(0.3)
        reste = s.defauts()
        s.fermer()
        self.log(f"Module 0x{adresse} : " + ("défauts effacés" if ok else "effacement non confirmé" + (f" ({s.refus})" if s.refus else "")) + f", {len(reste)} encore présent(s)")
        return {"adresse": adresse, "ok": ok, "refus": s.refus, "restants": reste}

    def effacer_modules(self):
        """Tous les modules du dernier scan qui ont des défauts, en une seule passe."""
        if not self.elm:
            raise ErreurElm("Pas de connexion")
        cibles = [m for m in self.modules if m["defauts"]]
        if not cibles:
            return []
        self._pause_live()
        ecu, out = getattr(self.session, "ecu", None) or charger_ecus()[0], []
        try:
            for m in cibles:
                try:
                    r = self._effacer_un(ecu, m["adresse"])
                    for d in r["restants"]:
                        d.update(self.base_defauts.fiche(d["code"], self.marque() or "FIAT"))
                    m["defauts"] = r["restants"]
                except ErreurElm as e:
                    r = {"adresse": m["adresse"], "ok": False, "refus": str(e), "restants": m["defauts"]}
                out.append({**r, "nom": m["nom"]})
            return out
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
