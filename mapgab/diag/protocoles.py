"""Couche APPLICATION : OBD-II standard (SAE J1979) et diagnostic constructeur Fiat/Alfa (KWP2000 K-line).
Chaque session passe par la garde lecture seule avant d'envoyer quoi que ce soit au véhicule."""
import json
import math
import random
import re
import time
from pathlib import Path
from . import garde
from .elm import ErreurElm

DONNEES = Path(__file__).resolve().parent / "donnees"


# ======================================================================
# OBD-II standard
# ======================================================================
def _u(b, i=0):
    return b[i]


# PID à plusieurs valeurs (diesels récents en EOBD : consignes turbo et rail lisibles sans protocole constructeur)
# id du canal : obd:PID:i ; (nom, unité, longueur mini de la réponse, fonction)
PIDS_MULTI = {
    0x70: [("Consigne turbo (demandée)", "kPa", 5, lambda b: _u16(b[1:3]) / 32),
           ("Pression turbo mesurée", "kPa", 5, lambda b: _u16(b[3:5]) / 32)],
    0x6D: [("Consigne rail (demandée)", "bar", 5, lambda b: _u16(b[1:3]) * 0.1),
           ("Pression de rampe mesurée", "bar", 5, lambda b: _u16(b[3:5]) * 0.1)],
    0x87: [("Pression collecteur absolue", "kPa", 3, lambda b: _u16(b[1:3]) / 32)],
}


def _u16(b, i=0):
    return b[i] * 256 + b[i + 1]


PIDS = {
    # pid: (nom, unité, nb octets, fonction)
    0x04: ("Charge moteur", "%", 1, lambda b: b[0] * 100 / 255),
    0x05: ("Température liquide refroidissement", "°C", 1, lambda b: b[0] - 40),
    0x0B: ("Pression collecteur (MAP)", "kPa", 1, lambda b: b[0]),
    0x0C: ("Régime moteur", "tr/min", 2, lambda b: _u16(b) / 4),
    0x0D: ("Vitesse", "km/h", 1, lambda b: b[0]),
    0x0E: ("Avance allumage", "°", 1, lambda b: b[0] / 2 - 64),
    0x0F: ("Température air admission", "°C", 1, lambda b: b[0] - 40),
    0x10: ("Débit d'air (MAF)", "g/s", 2, lambda b: _u16(b) / 100),
    0x11: ("Position papillon", "%", 1, lambda b: b[0] * 100 / 255),
    0x1F: ("Temps depuis démarrage", "s", 2, lambda b: _u16(b)),
    0x21: ("Distance avec voyant allumé", "km", 2, lambda b: _u16(b)),
    0x23: ("Pression rampe (relative)", "kPa", 2, lambda b: _u16(b) * 10),
    0x2C: ("Commande EGR", "%", 1, lambda b: b[0] * 100 / 255),
    0x2F: ("Niveau carburant", "%", 1, lambda b: b[0] * 100 / 255),
    0x31: ("Distance depuis effacement défauts", "km", 2, lambda b: _u16(b)),
    0x33: ("Pression atmosphérique", "kPa", 1, lambda b: b[0]),
    0x42: ("Tension calculateur", "V", 2, lambda b: _u16(b) / 1000),
    0x45: ("Papillon relatif", "%", 1, lambda b: b[0] * 100 / 255),
    0x46: ("Température ambiante", "°C", 1, lambda b: b[0] - 40),
    0x49: ("Pédale accélérateur D", "%", 1, lambda b: b[0] * 100 / 255),
    0x5C: ("Température huile", "°C", 1, lambda b: b[0] - 40),
    0x5E: ("Débit carburant", "l/h", 2, lambda b: _u16(b) / 20),
    0x5D: ("Avance injection", "°", 2, lambda b: (_u16(b) - 26880) / 128),
    0x61: ("Couple demandé conducteur", "%", 1, lambda b: b[0] - 125),
    0x62: ("Couple réel moteur", "%", 1, lambda b: b[0] - 125),
    0x63: ("Couple de référence", "Nm", 2, lambda b: _u16(b)),
}


def code_dtc(a, b):
    lettre = "PCBU"[a >> 6]
    return f"{lettre}{(a >> 4) & 3}{a & 0xF:X}{b >> 4:X}{b & 0xF:X}"


REFUS = {0x22: "conditions non remplies : contact mis, moteur arrêté", 0x21: "calculateur occupé, réessaie", 0x11: "effacement non géré par ce calculateur", 0x12: "effacement non géré par ce calculateur",
         0x33: "accès protégé par le constructeur", 0x78: "réponse en attente, relis les défauts"}


def motif_refus(rep, service):
    """Réponse négative 7F <service> <motif> -> texte clair."""
    m = next((r[2] for r in rep if len(r) >= 3 and r[0] == 0x7F and r[1] == service), None)
    return "" if m is None else REFUS.get(m, f"refusé par le calculateur (motif {m:02X})")


class SessionObd2:
    nom = "OBD standard"

    def __init__(self, elm, log):
        self.elm, self.log = elm, log
        self.pids = []

    def demarrer(self, proto=""):
        """proto : protocole trouvé la dernière fois ; l'interface l'essaie en premier, puis cherche les autres toute seule (ATSPA)."""
        self.elm.at(f"ATSPA{proto}" if re.fullmatch(r"[1-9A-C]", str(proto)) else "ATSP0")
        self.elm.at("ATST64")
        rep = self.req("0100", delai=8)
        self.elm.protocole = " ".join(self.elm.at("ATDPN"))
        self.pids = self._pids_supportes(rep)
        self.log(f"OBD standard : protocole {self.elm.protocole}, {len(self.pids)} paramètres disponibles")

    def req(self, hexa, delai=None, effacement=False):
        garde.verifier(hexa, effacement)
        return self.elm.envoyer(hexa, delai)

    def _pids_supportes(self, rep0):
        ok = set()
        base = 0
        rep = rep0
        while True:
            for r in rep:
                if len(r) >= 6 and r[0] == 0x41:
                    bits = int.from_bytes(bytes(r[2:6]), "big")
                    for i in range(32):
                        if bits & (1 << (31 - i)):
                            ok.add(base + i + 1)
            if (base + 0x20) not in ok or base >= 0x80:
                break
            base += 0x20
            try:
                rep = self.req(f"01{base:02X}")
            except ErreurElm:
                break
        return sorted(p for p in ok if p in PIDS or p in PIDS_MULTI)

    def canaux(self):
        out = []
        for p in self.pids:
            if p in PIDS:
                out.append({"id": f"obd:{p:02X}", "nom": PIDS[p][0], "unite": PIDS[p][1], "statut": "norme"})
            for i, (nom, unite, _, _) in enumerate(PIDS_MULTI.get(p, [])):
                out.append({"id": f"obd:{p:02X}:{i}", "nom": nom, "unite": unite, "statut": "norme"})
        return out

    def lire(self, ids):
        out, par_pid = {}, {}
        for cid in ids:
            par_pid.setdefault(int(cid.split(":")[1], 16), []).append(cid)
        for p, cids in par_pid.items():
            try:
                rep = self.req(f"01{p:02X}")
            except (ErreurElm, garde.Refus):
                continue
            for r in rep:
                if len(r) < 3 or r[0] != 0x41 or r[1] != p:
                    continue
                b = r[2:]
                for cid in cids:
                    parts = cid.split(":")
                    try:
                        if len(parts) == 3:
                            nom, _, n, f = PIDS_MULTI[p][int(parts[2])]
                        else:
                            nom, _, n, f = PIDS[p]
                        if len(b) >= n:
                            out[cid] = round(f(b), 3)
                    except (KeyError, IndexError, ZeroDivisionError):
                        pass
                break
        return out

    def identification(self):
        if getattr(self, "_ident", None):                 # le numéro de châssis ne change pas en route
            return dict(self._ident)
        info = {"protocole": self.elm.protocole}
        try:
            rep = self.req("0902", delai=5)
            vin = bytes(b for r in rep for b in r[3:] if 32 < b < 127).decode()
            info["VIN"] = vin[-17:] if len(vin) >= 17 else vin
            if len(vin) >= 17:
                self._ident = dict(info)
        except (ErreurElm, garde.Refus):
            pass
        return info

    def defauts(self):
        out = []
        for mode, statut in (("03", "mémorisé"), ("07", "en attente"), ("0A", "permanent")):
            try:
                rep = self.req(mode, delai=5)
            except (ErreurElm, garde.Refus):
                continue
            for r in rep:
                if not r or r[0] != int(mode, 16) + 0x40:
                    continue
                d = r[1:]
                if len(d) % 2 == 1:     # CAN : 1er octet = nombre de codes
                    d = d[1:]
                for i in range(0, len(d) - 1, 2):
                    if d[i] or d[i + 1]:
                        out.append({"code": code_dtc(d[i], d[i + 1]), "statut": statut, "source": "OBD"})
        return out

    def effacer(self):
        rep = self.req("04", delai=5, effacement=True)
        self.refus = motif_refus(rep, 0x04)
        return any(r and r[0] == 0x44 for r in rep)

    def fermer(self):
        pass


# ======================================================================
# Constructeur Fiat / Alfa : KWP2000 K-line (adressage physique)
# ======================================================================
def charger_ecus():
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((DONNEES).glob("*.json"))
            if "parametres" in f.read_text(encoding="utf-8")[:4000]]


class SessionKwp:
    nom = "Fiat / Alfa (KWP2000)"

    def __init__(self, elm, log, ecu: dict, adresse=None):
        self.elm, self.log, self.ecu = elm, log, ecu
        p = ecu["protocole"]
        self.adr, self.testeur = (adresse or p.get("adresse", "10")).upper(), p.get("testeur", "F1")
        self.params = [x for x in ecu["parametres"] if x.get("statut") not in ("non_applicable", "rejete")] \
            if self.adr == p.get("adresse", "10") else []

    # --- ouverture K-line : séquence d'AlfaLog (KLineSession.fiatTry / fiatProbe) ---
    def _sonder(self):
        a, t = self.adr, self.testeur
        self.elm.at(f"ATSH81{a}{t}")
        self.elm.at(f"ATWM81{a}{t}3E")
        dernier = ""
        for q in ("1A97", "3E", "2130"):
            try:
                for r in self.req(q, delai=6):
                    if r and r[0] in (0x5A, 0x7E, 0x61, 0x7F):
                        return True
            except ErreurElm as e:
                dernier = str(e)
                if "BUS INIT" in dernier.upper():
                    break
        return False

    def _essai(self, proto):
        self.elm.at("ATPC")
        time.sleep(max(0.0, 0.4 - (time.time() - getattr(self.elm, "derniere", 0))))   # bus au repos avant une nouvelle init (W5 ≥ 300 ms)
        for c in (f"ATSP{proto}", "ATIB10", "ATAL", "ATST62", f"ATSH81{self.adr}{self.testeur}"):
            self.elm.at(c)
        if proto == 4:
            self.elm.at(f"ATIIA{self.adr}")
        return self._sonder()                 # la 1re requête (1A 97) déclenche l'init, comme l'outil Fiat d'origine

    def ouvrir(self, attente_session=True, proto=0, bref=False):
        """Essai direct d'abord. L'attente de 5,5 s (P3max ISO 14230 : une ancienne session doit expirer) ne sert que si la voiture ne répond pas."""
        self.proto = 0
        connu = proto if proto in (4, 5) else 0
        if self._essai(connu or 5):
            self.proto = connu or 5
            return True
        if bref:                                # une seule tentative : l'OBD standard sera essayé ensuite
            return False
        if attente_session:
            self.elm.at("ATPC")
            time.sleep(5.5)
        for p in ((5, 5, 4) if attente_session else (5, 4)) if self.adr == "10" else ((5, 4) if attente_session else (4,) if connu != 4 else (5,)):
            if self._essai(p):
                self.proto = p
                return True
        return False

    def fermer(self):
        """Fin de communication propre (82) : le calculateur est libre tout de suite, la prochaine ouverture n'attend pas."""
        try:
            self.req("82", delai=1)
        except (ErreurElm, garde.Refus):
            pass
        self.elm.at("ATPC")

    def demarrer(self, proto=0, bref=False):
        if not self.ouvrir(attente_session=not isinstance(self.elm, ElmDemo), proto=proto, bref=bref):
            raise ErreurElm(f"calculateur 0x{self.adr} introuvable en K-line (broche 7). Contact mis ? Rallonge ?")
        ident = self.identification()
        attendu = self.ecu.get("reconnaissance", {}).get("egal")
        self.log(f"Mode Fiat : calculateur {self.ecu['nom']} à l'adresse 0x{self.adr}" +
                 (f" — référence lue {ident.get('materiel', '?')}" if ident else ""))
        if attendu and ident.get("materiel") and attendu not in ident.get("materiel", ""):
            self.log(f"Attention : référence attendue {attendu}, lue {ident.get('materiel')}")

    def req(self, hexa, delai=None, effacement=False):
        garde.verifier(hexa, effacement)
        return self.elm.envoyer(hexa, delai)

    def identification(self):
        if getattr(self, "_ident", None):
            return dict(self._ident)
        info = {}
        for opt, cle in (("92", "materiel"), ("94", "logiciel"), ("97", "code")):
            try:
                for r in self.req(f"1A{opt}"):
                    if r and r[0] == 0x5A:
                        txt = bytes(b for b in r[2:] if 32 <= b < 127).decode()
                        info[cle] = txt or " ".join(f"{b:02X}" for b in r[2:])
            except (ErreurElm, garde.Refus):
                pass
        self._ident = dict(info)
        return info

    def canaux(self):
        return [{"id": f"kwp:{p['lid']}:{p['octet']}", "nom": p["nom"], "unite": p["unite"], "statut": p["statut"]}
                for p in self.params]

    def lire(self, ids):
        par_lid = {}
        for cid in ids:
            _, lid, oc = cid.split(":")
            par_lid.setdefault(lid, []).append((cid, int(oc)))
        out = {}
        for lid, lst in par_lid.items():
            try:
                rep = self.req(f"21{lid}")
            except (ErreurElm, garde.Refus):
                continue
            for r in rep:
                if len(r) < 3 or r[0] != 0x61 or r[1] != int(lid, 16):
                    continue
                data = r[2:]
                for cid, oc in lst:
                    p = next(x for x in self.params if x["lid"] == lid and x["octet"] == oc)
                    n = p.get("longueur", 2)
                    if oc + n > len(data):
                        continue
                    v = int.from_bytes(bytes(data[oc:oc + n]), "big", signed=bool(p.get("signe")))
                    out[cid] = round(v * p.get("facteur", 1) + p.get("decalage", 0), 4)
                break
        return out

    def defauts(self):
        out = []
        try:
            rep = self.req("1800FF00", delai=4)
        except (ErreurElm, garde.Refus):
            return out
        for r in rep:
            if not r or r[0] != 0x58:
                continue
            d = r[2:]
            for i in range(0, len(d) - 2, 3):
                hi, lo, st = d[i], d[i + 1], d[i + 2]
                if hi or lo:
                    etat = {0x60: "mémorisé", 0x20: "présent", 0x40: "intermittent"}.get(st & 0x60, "")
                    out.append({"code": code_dtc(hi, lo), "statut": (etat + (", témoin allumé" if st & 0x80 else "")).strip(", ") or "?",
                                "octet_statut": f"{st:02X}", "source": f"Fiat 0x{self.adr}"})
        return out

    def effacer(self):
        rep = self.req("14FF00", delai=5, effacement=True)
        self.refus = motif_refus(rep, 0x14)
        return any(r and r[0] == 0x54 for r in rep)


# ======================================================================
# Mode démo (sans voiture) — reprend l'idée DemoSim d'AlfaLog
# ======================================================================
# ======================================================================
# Scan des modules K-line (repris d'AlfaLog ModuleScanner, partie K-line ; lecture seule)
# ======================================================================
def catalogue_vehicule():
    f = DONNEES / "alfa_gt_937.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"modules": [], "prise": [], "rallonges": []}


NOMS_ADRESSES = {"10": "Moteur", "11": "Moteur (2)", "12": "Moteur (3)", "13": "Boîte", "17": "Selespeed / boîte",
                 "18": "Boîte auto", "19": "Boîte", "20": "ABS / ESP", "28": "ABS (2)", "40": "Body computer",
                 "58": "Airbag", "59": "Airbag (2)", "60": "Tableau de bord", "61": "Xénon", "62": "Xénon (2)"}


def scanner_modules(elm, log, ecu, adresses=None, avance=None, connus=None, complet=True):
    """Essaie chaque adresse K-line, lit l'identification et les défauts de ceux qui répondent.
    connus = {adresse: protocole} du dernier scan : ils passent en premier, et suffisent quand complet est faux."""
    cat, connus = catalogue_vehicule(), {str(a).upper(): p for a, p in (connus or {}).items()}
    liste = [a for m in cat["modules"] if m.get("ligne") == "kline" for a in m.get("adresses", [])]
    adresses = list(dict.fromkeys(list(connus) + ((adresses or []) + liste + ["10", "20", "58", "17", "61", "11", "12", "13", "28", "59"] if complet or not connus else [])))
    trouves = []
    for i, a in enumerate(adresses):
        if avance:
            avance(f"Adresse 0x{a} ({i + 1}/{len(adresses)})…")
        s = SessionKwp(elm, log, ecu, adresse=a)
        try:
            ok = s.ouvrir(attente_session=False, proto=connus.get(a, 0))
        except ErreurElm:
            ok = False
        if not ok:
            continue
        mod = next((m for m in cat["modules"] if a in m.get("adresses", [])), {})
        info = {"adresse": a, "nom": mod.get("nom") or NOMS_ADRESSES.get(a, "Module"), "ident": s.identification(), "protocole": s.proto,
                "rallonge": mod.get("rallonge", ""), "defauts": s.defauts()}
        s.fermer()
        log(f"Module 0x{a} ({info['nom']}) : {len(info['defauts'])} défaut(s)")
        trouves.append(info)
    return trouves


class ElmDemo:
    version = "Démo MapGab"
    protocole = "simulation"
    ouvert = True

    def __init__(self):
        self.t0 = time.time()
        self.cible = "10"
        self.reserve, self.derniere, self.efface = None, 0.0, set()

    def at(self, c, delai=None):
        if c.upper().startswith("ATSH81"):
            self.cible = c[6:8].upper()
        return ["OK"]

    def fermer(self):
        pass

    def _etat(self):
        t = time.time() - self.t0
        phase = (t % 30) / 30
        rpm = 850 + 3400 * max(0, math.sin(phase * math.pi)) ** 1.5
        charge = max(0, math.sin(phase * math.pi))
        return rpm, charge

    def envoyer(self, hexa, delai=None):
        rpm, ch = self._etat()
        h = hexa.upper()
        if self.cible not in ("10", "20") and not h.startswith(("01", "03", "04", "07", "09", "0A")):
            raise ErreurElm("NO DATA")
        if h == "0100":
            return [[0x41, 0x00, 0x18, 0x3B, 0x80, 0x11]]
        if h.startswith("01"):
            p = int(h[2:4], 16)
            vals = {0x0C: [int(rpm * 4) >> 8, int(rpm * 4) & 255], 0x0D: [int(ch * 120)], 0x05: [130],
                    0x0B: [int(100 + 120 * ch)], 0x04: [int(ch * 255)], 0x10: [0, int(20 + 120 * ch)], 0x0F: [75], 0x33: [100]}
            return [[0x41, p] + vals.get(p, [0, 0])]
        if h.startswith("21"):
            lid = int(h[2:4], 16)
            v = {0x30: rpm / 0.25, 0x59: 1000 + 1500 * ch, 0x58: 1000 + 1550 * ch, 0x66: (8 + 52 * ch) / 0.003,
                 0x67: (8 + 54 * ch) / 0.003, 0xA0: (300 + 1200 * ch) / 0.05, 0xA2: (300 + 1250 * ch) / 0.05,
                 0x5B: 400 + 800 * ch, 0x5C: 420 + 780 * ch, 0x42: (1.2 + 20 * ch) / 0.0004, 0x3E: ch * 1000,
                 0xB1: 990, 0xBC: 13.9 / 0.0005}.get(lid, 0)
            v *= random.uniform(0.995, 1.005)
            v = max(0, int(v)) & 0xFFFF
            return [[0x61, lid, v >> 8, v & 255, 0, 0]]
        if h.startswith("1A"):
            return [[0x5A, int(h[2:4], 16)] + list(b"0281015228" if self.cible == "10" else b"0265950442")]
        if h == "3E":
            return [[0x7E]]
        if h in ("03", "1800FF00"):
            if self.cible in self.efface:
                return [[0x43, 0x00]] if h == "03" else [[0x58, 0x00]]
            return [[0x43, 0x02, 0x34, 0x00, 0x00]] if h == "03" else [[0x58, 0x02, 0x02, 0x37, 0x60, 0x04, 0x01, 0x20]]
        if h in ("07", "0A"):
            return [[int(h, 16) + 0x40]]
        if h == "82":
            return [[0xC2]]
        if h in ("04", "14FF00"):
            self.efface.add(self.cible)
            return [[0x44]] if h == "04" else [[0x54, 0xFF, 0x00]]
        if h == "0902":
            return [[0x49, 0x02, 0x01] + list(b"ZAR93700005123456")]
        return []


# ======================================================================
# Fiches défaut : voir defauts.py (base multimarque)
# ======================================================================
from .defauts import BaseDefauts, regrouper  # noqa: E402,F401 — base multimarque
