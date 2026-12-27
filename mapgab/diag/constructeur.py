"""Protocole constructeur téléchargé automatiquement (base communautaire OBDb, github.com/OBDb, licence CC-BY-SA-4.0).

À la connexion en OBD standard sur un bus CAN :
  1. le VIN donne la marque, l'année modèle et parfois le modèle ;
  2. MapGab cherche le jeu de paramètres du modèle (sinon de la marque) dans l'OBDb et le met en cache
     (bibliotheque/protocoles) : il resservira même sans Internet ;
  3. chaque paramètre constructeur (service 0x22, lecture seule) est testé sur la voiture : seuls ceux qui
     répondent sont gardés ;
  4. rien trouvé, rien qui répond, ou bus K-line : on reste sur le protocole générique OBD.
"""
import json
import re
import time
from pathlib import Path

from .elm import ErreurElm
from . import garde

CACHE = Path(__file__).resolve().parents[2] / "bibliotheque" / "protocoles"
RAW = "https://raw.githubusercontent.com/OBDb/{repo}/main/signalsets/v3/default.json"
API = "https://api.github.com/search/repositories?q=org:OBDb+{q}&per_page=100"

WMI = {  # préfixe du VIN -> nom de la marque dans l'OBDb
    "WVW": "Volkswagen", "WV1": "Volkswagen", "WV2": "Volkswagen", "WV3": "Volkswagen", "3VW": "Volkswagen",
    "WAU": "Audi", "WUA": "Audi", "TRU": "Audi", "VSS": "Seat", "TMB": "Skoda", "WP0": "Porsche", "WP1": "Porsche",
    "ZAR": "Alfa-Romeo", "ZFA": "Fiat", "ZLA": "Lancia", "ZFF": "Ferrari", "ZAM": "Maserati", "ZHW": "Lamborghini",
    "VF1": "Renault", "VF6": "Renault", "UU1": "Dacia", "VF3": "Peugeot", "VR3": "Peugeot", "VF7": "Citroen", "VR7": "Citroen",
    "VR1": "DS", "WBA": "BMW", "WBS": "BMW", "WBY": "BMW", "WMW": "Mini", "WDB": "Mercedes-Benz", "WDD": "Mercedes-Benz",
    "W1K": "Mercedes-Benz", "WDC": "Mercedes-Benz", "WF0": "Ford", "1FA": "Ford", "1FT": "Ford", "W0L": "Opel", "W0V": "Opel",
    "JTD": "Toyota", "JTE": "Toyota", "JTN": "Toyota", "SB1": "Toyota", "VNK": "Toyota", "NMT": "Toyota", "JHM": "Honda",
    "SHH": "Honda", "JN1": "Nissan", "SJN": "Nissan", "VSK": "Nissan", "JMZ": "Mazda", "JS2": "Suzuki", "TSM": "Suzuki",
    "KMH": "Hyundai", "TMA": "Hyundai", "KNA": "Kia", "U5Y": "Kia", "YV1": "Volvo", "SAL": "Land-Rover", "SAJ": "Jaguar",
    "JF1": "Subaru", "JMB": "Mitsubishi", "5YJ": "Tesla", "LRW": "Tesla", "1C4": "Jeep", "ZAC": "Jeep", "1G1": "Chevrolet",
}
VAG_MODELES = {  # positions 7-8 du VIN VAG -> modèle
    "1K": "Golf", "5K": "Golf", "AJ": "Golf", "5G": "Golf", "AU": "Golf", "CD": "Golf", "1J": "Golf",
    "6R": "Polo", "6C": "Polo", "AW": "Polo", "9N": "Polo", "3C": "Passat", "36": "Passat", "3G": "Passat",
    "5N": "Tiguan", "AD": "Tiguan", "13": "Scirocco", "1T": "Touran", "7N": "Sharan", "16": "Jetta", "AA": "Up",
    "7P": "Touareg", "2H": "Amarok", "7H": "Transporter", "7E": "Transporter", "SH": "T-Roc", "A1": "T-Roc",
}
ANNEES = "ABCDEFGHJKLMNPRSTVWXY123456789"
UNITES = {"celsius": "°C", "volts": "V", "percent": "%", "kilometersPerHour": "km/h", "rpm": "tr/min", "bars": "bar",
          "kilopascal": "kPa", "hectopascal": "hPa", "millibars": "mbar", "newtonMeters": "Nm", "amps": "A", "liters": "l",
          "kilometers": "km", "milligramsPerStroke": "mg/cp", "gramsPerSecond": "g/s", "kilogramsPerHour": "kg/h",
          "degrees": "°", "milliseconds": "ms", "seconds": "s", "scalar": "", "unknown": "", "offon": "", "noyes": "",
          "ampereHours": "Ah", "centimeters": "cm", "metersPerSecondSquared": "m/s²", "microseconds": "µs",
          "litersPerHour": "l/h", "millimeters": "mm", "hertz": "Hz", "ohms": "Ω", "watts": "W", "kilowatts": "kW"}
# traduction des paramètres utiles à MapGab (reconnaissance par log) : motif anglais -> nom français
TRADUCTIONS = [
    (r"specified.*(boost|charge) pressure|(boost|charge) pressure.*(specified|desired|target|set ?point)", "Consigne turbo (demandée)"),
    (r"(boost|charge) pressure.*(actual|measured)|^(boost|charge) pressure$", "Pression turbo mesurée"),
    (r"specified value rail pressure|rail pressure.*(specified|desired|target|set ?point)", "Consigne rail (demandée)"),
    (r"rail pressure.*(actual|measured)|^(fuel )?rail pressure$|high fuel pressure$", "Pression de rampe mesurée"),
    (r"(driver|requested|desired).*torque|torque.*(request|desired)", "Couple demandé conducteur"),
    (r"^engine speed$|^engine rpm$|^rpm$", "Régime moteur"),
    (r"accelerator pedal", "Pédale accélérateur"),
    (r"(mean |total )?injection quantity|injected quantity|fuel quantity", "Quantité injectée"),
    (r"(specified|desired|target).*air mass|air mass.*(specified|desired)", "Masse d'air demandée"),
    (r"air mass|mass air flow", "Masse d'air mesurée"),
    (r"(start of )?injection timing|injection angle|start of injection", "Avance injection"),
    (r"atmospheric pressure|ambient (air )?pressure|barometric", "Pression atmosphérique"),
    (r"exhaust gas temperature|egt", "Température échappement"),
]


def marque_annee(vin):
    vin = (vin or "").strip().upper()
    if len(vin) < 11:
        return None, None, None
    marque = WMI.get(vin[:3]) or WMI.get(vin[:2] + "1")
    annee = None
    c = vin[9]
    if c in ANNEES:
        i = ANNEES.index(c)
        actuelle = time.localtime().tm_year + 1
        annee = max(a for a in (1980 + i, 2010 + i, 2040 + i) if a <= actuelle)
    modele = VAG_MODELES.get(vin[6:8]) if marque in ("Volkswagen",) else None
    return marque, annee, modele


def _get(url, timeout=15):
    import requests
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "MapGab"})
    r.raise_for_status()
    return r


def depots(marque, log=print):
    """Liste des jeux de paramètres OBDb de la marque (mise en cache)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"_liste_{marque}.json"
    try:
        items = _get(API.format(q=marque)).json().get("items", [])
        noms = sorted({it["name"] for it in items if it["name"].lower().startswith(marque.lower())})
        f.write_text(json.dumps(noms), encoding="utf-8")
        return noms
    except Exception as e:  # noqa
        if f.exists():
            log(f"Internet indisponible ({e.__class__.__name__}) : liste des modèles {marque} reprise du cache")
            return json.loads(f.read_text(encoding="utf-8"))
        log(f"Recherche Internet du protocole {marque} impossible : {e}")
        return []


def telecharger(repo, log=print):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{repo}.json"
    try:
        txt = _get(RAW.format(repo=repo)).text
        json.loads(txt)
        f.write_text(txt, encoding="utf-8")
        log(f"Protocole constructeur téléchargé : OBDb {repo}")
    except Exception as e:  # noqa
        if not f.exists():
            log(f"Téléchargement de OBDb {repo} impossible : {e}")
            return None
        log(f"Internet indisponible : protocole {repo} repris du cache")
    return json.loads(f.read_text(encoding="utf-8"))


def choisir_depot(marque, modele, noms):
    if not noms:
        return None
    if modele:
        exact = f"{marque}-{modele}".lower()
        for n in noms:
            if n.lower() == exact:
                return n
        for n in noms:
            if n.lower().startswith(exact):
                return n
    for n in noms:
        if n.lower() == marque.lower():
            return n
    return None


def _garde_annee(filtre, annee):
    if not filtre or not annee:
        return True
    ok = False
    if "to" in filtre and annee <= filtre["to"]:
        ok = True
    if "from" in filtre and annee >= filtre["from"]:
        ok = True
    if annee in filtre.get("years", []):
        ok = True
    return ok


def _traduire(nom):
    n = nom.lower()
    for motif, fr in TRADUCTIONS:
        if re.search(motif, n):
            return f"{fr} — {nom}"
    return nom


def canaux_depuis(jeu, annee, depot):
    """Transforme un jeu OBDb en paramètres MapGab (lecture seule, service 0x22 ou 0x01)."""
    cmds = []
    for c in jeu.get("commands", []):
        if not _garde_annee(c.get("filter"), annee):
            continue
        (svc, did), = c["cmd"].items()
        if int(svc, 16) not in garde.AUTORISES:
            continue
        hdr = c.get("hdr", "7E0")
        rax = c.get("rax") or (f"{int(hdr, 16) + 8:03X}" if hdr.startswith("7E") else "")
        sigs = []
        for i, s in enumerate(c.get("signals", [])):
            fm = s.get("fmt", {})
            if "len" not in fm or "map" in fm and fm.get("len", 0) <= 1:
                continue
            sigs.append({"id": f"cst:{hdr}:{rax}:{svc}{did}:{i}", "nom": _traduire(s.get("name", s.get("id", "?"))),
                         "unite": UNITES.get(fm.get("unit"), fm.get("unit") or ""), "statut": f"OBDb {depot}",
                         "bix": fm.get("bix", 0), "len": fm["len"], "mul": fm.get("mul", 1), "div": fm.get("div", 1),
                         "add": fm.get("add", 0), "signe": bool(fm.get("sign"))})
        if sigs:
            cmds.append({"hdr": hdr, "rax": rax, "trame": f"{svc}{did}", "signaux": sigs})
    return cmds


def decoder(sig, octets):
    """octets : données après l'en-tête de réponse (62 DID DID ou 41 PID)."""
    debut, n = sig["bix"], sig["len"]
    if (debut + n + 7) // 8 > len(octets):
        return None
    v = int.from_bytes(bytes(octets), "big")
    total = len(octets) * 8
    brut = (v >> (total - debut - n)) & ((1 << n) - 1)
    if sig["signe"] and brut >= 1 << (n - 1):
        brut -= 1 << n
    return round(brut * sig["mul"] / sig["div"] + sig["add"], 4)


class SessionConstructeur:
    """Enveloppe la session OBD standard et ajoute les paramètres constructeur qui répondent."""

    def __init__(self, base, cmds, depot, log):
        self.base, self.cmds, self.depot, self.log = base, cmds, depot, log
        self.elm = base.elm
        self.nom = f"OBD + constructeur ({depot})"
        self._entete = None
        self.par_id = {s["id"]: (c, s) for c in cmds for s in c["signaux"]}

    def __getattr__(self, k):              # défauts, identification… : session standard (en-tête fonctionnel)
        v = getattr(self.base, k)
        if not callable(v):
            return v

        def appel(*a, **kw):
            self._standard()
            return v(*a, **kw)
        return appel

    def _cible(self, hdr, rax):
        if self._entete == (hdr, rax):
            return
        self._entete = None                 # si la liaison est coupée au milieu, l'en-tête sera reposé
        self.elm.at(f"ATSH{hdr}")
        self.elm.at(f"ATCRA{rax}" if rax else "ATAR")
        self._entete = (hdr, rax)

    def _standard(self):
        if self._entete != ("7DF", ""):
            self._entete = None
            self.elm.at("ATSH7DF")
            self.elm.at("ATAR")
            self._entete = ("7DF", "")

    def _requete(self, c):
        self._cible(c["hdr"], c["rax"])
        garde.verifier(c["trame"])
        rep = self.elm.envoyer(c["trame"])
        attendu = int(c["trame"][:2], 16) + 0x40
        n_id = (len(c["trame"]) - 2) // 2
        for r in rep:
            if r and r[0] == attendu:
                return r[1 + n_id:]
        return None

    def sonder(self, prog=None):
        """Garde uniquement les commandes auxquelles la voiture répond."""
        gardees = []
        for i, c in enumerate(self.cmds, 1):
            if prog:
                prog(i, len(self.cmds))
            try:
                if self._requete(c) is not None:
                    gardees.append(c)
            except (ErreurElm, garde.Refus):
                pass
        self.cmds = gardees
        self.par_id = {s["id"]: (c, s) for c in gardees for s in c["signaux"]}
        self._standard()
        return len(gardees)

    def canaux(self):
        return self.base.canaux() + [{k: s[k] for k in ("id", "nom", "unite", "statut")}
                                     for c in self.cmds for s in c["signaux"]]

    def lire(self, ids):
        std = [i for i in ids if not i.startswith("cst:")]
        out = {}
        groupes = {}
        for i in ids:
            if i in self.par_id:
                c, s = self.par_id[i]
                groupes.setdefault(id(c), (c, []))[1].append(s)
        for c, sigs in groupes.values():
            try:
                data = self._requete(c)
            except (ErreurElm, garde.Refus):
                continue
            if data is None:
                continue
            for s in sigs:
                v = decoder(s, data)
                if v is not None:
                    out[s["id"]] = v
        if std:
            self._standard()
            out.update(self.base.lire(std))
        return out


def preparer(session, log=print, prog=None, depot_force=None):
    """Renvoie une SessionConstructeur prête, ou None (on garde le générique)."""
    proto = str(getattr(session.elm, "protocole", ""))
    if not re.search(r"\b(A?[6-9]|ISO 15765|CAN)\b", proto, re.I):
        log("Bus non CAN (K-line) : les protocoles constructeur OBDb ne s'appliquent pas, protocole générique utilisé")
        return None
    vin = (session.identification() or {}).get("VIN", "")
    marque, annee, modele = marque_annee(vin)
    if not depot_force and not marque:
        log(f"Marque non reconnue depuis le VIN ({vin or 'VIN illisible'}) : protocole générique utilisé")
        return None
    if depot_force:
        depot = depot_force
    else:
        log(f"VIN {vin} : {marque}{' ' + modele if modele else ''}, année {annee or '?'} — recherche du protocole constructeur…")
        depot = choisir_depot(marque, modele, depots(marque, log))
    if not depot:
        log(f"Aucun protocole constructeur trouvé pour {marque} : protocole générique utilisé")
        return None
    jeu = telecharger(depot, log)
    if not jeu:
        return None
    cmds = canaux_depuis(jeu, annee, depot)
    if not cmds:
        log(f"OBDb {depot} : aucun paramètre pour cette année : protocole générique utilisé")
        return None
    sc = SessionConstructeur(session, cmds, depot, log)
    log(f"Test des {len(cmds)} paramètres constructeur sur la voiture…")
    n = sc.sonder(prog)
    if not n:
        log(f"La voiture ne répond à aucun paramètre de OBDb {depot} : protocole générique utilisé")
        return None
    sc.marque, sc.annee, sc.vin = marque, annee, vin
    log(f"Protocole constructeur actif : OBDb {depot}, {n} requêtes / {sum(len(c['signaux']) for c in sc.cmds)} paramètres en plus du générique")
    return sc
