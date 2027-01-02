"""Quel véhicule pour ce fichier ? Marque, modèle et moteur déduits pour TOUTE carto glissée dans MapGab.

Plusieurs indices votent, chacun avec son poids :
  profil intégré (sûr) > chaînes du fichier (ident VAG « R4 1,6l TDI », code moteur…) > bibliothèque (dossiers et noms
  des fichiers du même logiciel) > nom du fichier > recherche Internet sur le n° de logiciel / matériel.
Le résultat est gardé par logiciel dans bibliotheque/vehicules.json : Internet n'est interrogé qu'une fois.
Il sert à la recherche manuelle d'ECM Titanium (Marque / Modèle) et s'affiche dans l'onglet Fichier."""
import json
import re
import threading
from collections import defaultdict
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
CACHE = RACINE / "bibliotheque" / "vehicules.json"
_VERROU = threading.Lock()

# marque : (motif de la marque, modèles connus) — noms des marques tels qu'ECM Titanium les affiche
MARQUES = {
    "ALFA ROMEO": (r"alfa|romeo", ["GT", "GTV", "147", "156", "159", "166", "MITO", "GIULIETTA", "BRERA", "SPIDER",
                                   "GIULIA", "STELVIO", "TONALE"]),
    "LANCIA": (r"lancia", ["DELTA", "MUSA", "YPSILON", "THESIS", "LYBRA", "PHEDRA", "THEMA", "VOYAGER"]),
    "FIAT": (r"\bfiat\b", ["PUNTO", "GRANDE PUNTO", "BRAVO", "STILO", "DOBLO", "PANDA", "500", "500X", "500L", "CROMA",
                           "DUCATO", "SEDICI", "MULTIPLA", "IDEA", "QUBO", "FIORINO", "TIPO", "FREEMONT", "SCUDO"]),
    "VOLKSWAGEN": (r"\bvw\b|volkswagen", ["GOLF", "POLO", "PASSAT", "TOURAN", "TIGUAN", "CADDY", "JETTA", "SHARAN",
                                          "TRANSPORTER", "CRAFTER", "SCIROCCO", "AMAROK", "TOUAREG", "EOS", "BEETLE", "UP", "ARTEON"]),
    "AUDI": (r"\baudi\b", ["A1", "A3", "A4", "A5", "A6", "A8", "Q2", "Q3", "Q5", "Q7", "TT"]),
    "SEAT": (r"\bseat\b", ["IBIZA", "LEON", "ALTEA", "TOLEDO", "ALHAMBRA", "EXEO", "ATECA"]),
    "SKODA": (r"skoda", ["OCTAVIA", "FABIA", "SUPERB", "YETI", "ROOMSTER", "RAPID", "KODIAQ"]),
    "BMW": (r"\bbmw\b", []),
    "MERCEDES": (r"mercedes", []),
    "PEUGEOT": (r"peugeot", ["206", "207", "208", "307", "308", "407", "508", "3008", "5008", "PARTNER", "EXPERT"]),
    "CITROEN": (r"citro[eë]n", ["C3", "C4", "C5", "BERLINGO", "JUMPY", "PICASSO"]),
    "RENAULT": (r"renault", ["CLIO", "MEGANE", "LAGUNA", "SCENIC", "KANGOO", "TRAFIC", "MASTER"]),
    "OPEL": (r"\bopel\b", ["ASTRA", "CORSA", "VECTRA", "ZAFIRA", "INSIGNIA", "MERIVA"]),
    "FORD": (r"\bford\b", ["FOCUS", "FIESTA", "MONDEO", "C-MAX", "S-MAX", "KUGA", "TRANSIT"]),
}
# un modèle seul suffit souvent à trouver la marque (noms de fichiers : « golf6_client », « lanciadelta »…)
MODELE_SEUL = {"golf": ("VOLKSWAGEN", "GOLF"), "polo": ("VOLKSWAGEN", "POLO"), "passat": ("VOLKSWAGEN", "PASSAT"),
               "touran": ("VOLKSWAGEN", "TOURAN"), "tiguan": ("VOLKSWAGEN", "TIGUAN"), "caddy": ("VOLKSWAGEN", "CADDY"),
               "delta": ("LANCIA", "DELTA"), "musa": ("LANCIA", "MUSA"), "ypsilon": ("LANCIA", "YPSILON"),
               "giulietta": ("ALFA ROMEO", "GIULIETTA"), "mito": ("ALFA ROMEO", "MITO"), "brera": ("ALFA ROMEO", "BRERA"),
               "octavia": ("SKODA", "OCTAVIA"), "fabia": ("SKODA", "FABIA"), "superb": ("SKODA", "SUPERB"),
               "ibiza": ("SEAT", "IBIZA"), "leon": ("SEAT", "LEON"), "doblo": ("FIAT", "DOBLO"),
               "ducato": ("FIAT", "DUCATO"), "punto": ("FIAT", "PUNTO"), "stilo": ("FIAT", "STILO"),
               "megane": ("RENAULT", "MEGANE"), "clio": ("RENAULT", "CLIO"), "astra": ("OPEL", "ASTRA"),
               "focus": ("FORD", "FOCUS"), "transit": ("FORD", "TRANSIT")}
# codes moteur VAG courants : (cylindrée, type, puissance ch)
CODES_VAG = {"CAYC": (1600, "TDI", 105), "CAYB": (1600, "TDI", 90), "CAYA": (1600, "TDI", 75),
             "CFHC": (2000, "TDI", 140), "CFHB": (2000, "TDI", 136), "CBAB": (2000, "TDI", 140), "CBDB": (2000, "TDI", 140),
             "CFFB": (2000, "TDI", 140), "CJAA": (2000, "TDI", 140), "CLHA": (1600, "TDI", 105), "CRKB": (2000, "TDI", 150),
             "BKD": (2000, "TDI", 140), "BXE": (1900, "TDI", 105), "BLS": (1900, "TDI", 105), "BKC": (1900, "TDI", 105),
             "AXR": (1900, "TDI", 100), "ASZ": (1900, "TDI", 130), "ARL": (1900, "TDI", 150), "AJM": (1900, "TDI", 115),
             "BMM": (2000, "TDI", 140), "BMN": (2000, "TDI", 170), "CBBB": (2000, "TDI", 170), "CEGA": (2000, "TDI", 170)}
MOTEUR = re.compile(r"(?<![\d.])([1-4])\s?[.,]\s?(\d)\s*(?:l\b|L\b)?\s*(?:16v|8v)?\s*"
                    r"(JTDM|JTD|M-?JET|MULTIJET|TDI|CDTI|HDI|DCI|CRDI|TDCI|CDI|TSI|TFSI|FSI|JTS|TBI|T-?JET|VTI|THP|D)\b", re.I)
PUISSANCE = re.compile(r"\b(\d{2,3})\s*(?:ch|cv|hp|ps)\b", re.I)
ECUS_DIESEL = re.compile(r"EDC|PCR|SID|MJD|DCM|DDCR", re.I)


def _cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def _garder(cle, v):
    with _VERROU:
        c = _cache()
        c[cle] = v
        try:
            CACHE.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:  # noqa
            pass


def indices_texte(t):
    """Indices tirés d'un texte libre (nom de fichier, dossier, titre de page) : marque, modèle, moteur, puissance."""
    t = t or ""
    tn = re.sub(r"[_\-]+", " ", t)
    out = {}
    for marque, (motif, modeles) in MARQUES.items():
        if re.search(motif, tn, re.I):
            out["marque"] = marque
            for mo in sorted(modeles, key=len, reverse=True):
                if re.search(r"(?<![A-Za-z0-9])" + re.escape(mo) + r"(?![A-Za-z0-9])", tn, re.I):
                    out["modele"] = mo
                    break
            break
    if "modele" not in out:
        for mot, (ma, mo) in MODELE_SEUL.items():
            if re.search(mot, tn, re.I) and out.get("marque", ma) == ma:
                out["marque"], out["modele"] = ma, mo
                break
    m = MOTEUR.search(tn)
    if m:
        out["cylindree"] = int(m.group(1)) * 1000 + int(m.group(2)) * 100
        typ = m.group(3).upper().replace("-", "")
        out["moteur"] = f"{m.group(1)}.{m.group(2)} {'MULTIJET' if typ in ('MJET', 'MULTIJET') else typ}"
    for code, (cyl, typ, ch) in CODES_VAG.items():
        if re.search(rf"(?<![A-Z0-9]){code}(?![A-Z0-9])", t):
            out.setdefault("cylindree", cyl)
            out.setdefault("moteur", f"{cyl / 1000:.1f} {typ} ({code})")
            out.setdefault("puissance", ch)
            break
    p = PUISSANCE.search(tn)
    if p and 40 <= int(p.group(1)) <= 400:
        out["puissance"] = int(p.group(1))
    return out


def _chaines(data):
    """Textes du fichier qui décrivent le moteur (ident VAG « R4 1,6l TDI », « 1.9 JTD », code moteur…)."""
    out = []
    for m in re.finditer(rb"[\x20-\x7e]{5,60}", data):
        s = m.group().decode("ascii", "ignore")
        if MOTEUR.search(s) or re.search(r"\bR[456]\s?[12]?[,.]\d\s?l|V[68]\s?[23][,.]\d", s) or \
                any(re.search(rf"(?<![A-Z0-9]){c}(?![A-Z0-9])", s) for c in CODES_VAG):
            out.append(s.strip())
        if len(out) >= 12:
            break
    return out


def _biblio(sw, ecu):
    """Dossiers et noms des fichiers de la bibliothèque qui ont le même logiciel (ou, à défaut, rien)."""
    if not sw:
        return []
    try:
        from . import biblio
        db = biblio._db()
        return [r[0] for r in db.execute("SELECT chemin FROM fichiers WHERE logiciel=? LIMIT 80", (sw,))]
    except Exception:  # noqa
        return []


def _web(sw, materiel, famille, log, ref=None, vin=None):
    try:
        from . import web
    except Exception:  # noqa
        return []
    requetes = []
    if sw:
        requetes.append(f"{sw} {famille}".strip())
    if materiel:
        requetes.append(f"{materiel} {sw or famille}".strip())
    if ref:                                   # n° de pièce constructeur (Fiat 55…, VAG 03L906…) : souvent le plus parlant
        requetes.append(f"{ref} calculateur moteur")
    if vin:                                   # décodeurs de VIN en ligne : modèle et moteur exacts
        requetes.insert(0, f"{vin} VIN décodage")
    cles = [c for c in (sw, materiel, ref, vin) if c]
    textes = []
    for q in requetes[:4]:
        try:
            res = web.rechercher(q, 8)
        except Exception:  # noqa
            continue
        if isinstance(res, list):
            textes += [f"{r.get('titre', '')} {r.get('extrait', '')}" for r in res
                       if any(c in r.get("titre", "") + r.get("extrait", "") for c in cles)]
    if textes:
        log(f"Véhicule : {len(textes)} page(s) Internet citent ce logiciel")
    return textes


# VIN (n° de châssis) : les 3 premiers caractères (WMI) donnent le constructeur à coup sûr, le 10e l'année.
WMI = {"ZAR": "ALFA ROMEO", "ZLA": "LANCIA", "ZFA": "FIAT", "ZFC": "FIAT", "ZFF": "FERRARI", "ZHW": "LAMBORGHINI",
       "ZAM": "MASERATI", "ZCF": "IVECO",
       "WVW": "VOLKSWAGEN", "WV1": "VOLKSWAGEN", "WV2": "VOLKSWAGEN", "WV3": "VOLKSWAGEN", "WVG": "VOLKSWAGEN",
       "VWV": "VOLKSWAGEN", "3VW": "VOLKSWAGEN", "9BW": "VOLKSWAGEN", "1VW": "VOLKSWAGEN",
       "WAU": "AUDI", "WA1": "AUDI", "WUA": "AUDI", "TRU": "AUDI", "VSS": "SEAT", "TMB": "SKODA",
       "WP0": "PORSCHE", "WP1": "PORSCHE",
       "WBA": "BMW", "WBS": "BMW", "WBY": "BMW", "WBX": "BMW", "WMW": "MINI",
       "WDD": "MERCEDES", "WDB": "MERCEDES", "WDC": "MERCEDES", "WDF": "MERCEDES", "W1K": "MERCEDES", "W1N": "MERCEDES",
       "W1V": "MERCEDES", "WME": "SMART",
       "VF3": "PEUGEOT", "VR3": "PEUGEOT", "VF7": "CITROEN", "VR7": "CITROEN", "VR1": "DS",
       "VF1": "RENAULT", "VF6": "RENAULT", "UU1": "DACIA",
       "W0L": "OPEL", "W0V": "OPEL", "VSX": "OPEL", "WF0": "FORD", "WFO": "FORD",
       "SAJ": "JAGUAR", "SAL": "LAND ROVER", "YV1": "VOLVO", "YV4": "VOLVO", "YS3": "SAAB",
       "JTD": "TOYOTA", "VNK": "TOYOTA", "SB1": "TOYOTA", "NMT": "TOYOTA", "SJN": "NISSAN", "VSK": "NISSAN",
       "JN1": "NISSAN", "KMH": "HYUNDAI", "TMA": "HYUNDAI", "KNA": "KIA", "U5Y": "KIA", "JMZ": "MAZDA",
       "JF1": "SUBARU", "JHM": "HONDA", "SHH": "HONDA", "TSM": "SUZUKI", "JMB": "MITSUBISHI", "XTA": "LADA",
       "VF9": "BUGATTI"}
# modèle (et génération) d'après le VIN : VAG = caractères 7-8 ; groupe Fiat = caractères 4-6 (n° de projet)
VIN_VAG = {
    # Volkswagen
    "1J": ("GOLF", "Golf 4 / Bora (1997-2004)"), "1K": ("GOLF", "Golf 5 / Jetta (2003-2009), ou Golf 6 break"),
    "5K": ("GOLF", "Golf 6 (2008-2012)"), "5M": ("GOLF", "Golf Plus (2005-2014)"), "AU": ("GOLF", "Golf 7 (2012-2020)"),
    "5G": ("GOLF", "Golf 7 (2012-2020)"), "CD": ("GOLF", "Golf 8 (2019-)"), "16": ("JETTA", "Jetta 6 (2010-2018)"),
    "6N": ("POLO", "Polo 3 (1994-2001)"), "9N": ("POLO", "Polo 4 (2001-2009)"), "6R": ("POLO", "Polo 5 (2009-2014)"),
    "6C": ("POLO", "Polo 5 restylée (2014-2017)"), "AW": ("POLO", "Polo 6 (2017-)"),
    "3B": ("PASSAT", "Passat B5 (1996-2005)"), "3C": ("PASSAT", "Passat B6/B7 (2005-2014)"),
    "36": ("PASSAT", "Passat B7 (2010-2014)"), "3G": ("PASSAT", "Passat B8 (2014-)"), "3H": ("ARTEON", "Arteon (2017-)"),
    "1T": ("TOURAN", "Touran 1 (2003-2015)"), "5T": ("TOURAN", "Touran 2 (2015-)"),
    "5N": ("TIGUAN", "Tiguan 1 (2007-2016)"), "AD": ("TIGUAN", "Tiguan 2 (2016-)"),
    "2K": ("CADDY", "Caddy 3 (2003-2020)"), "7H": ("TRANSPORTER", "T5 (2003-2015)"), "7E": ("TRANSPORTER", "T5/T6"),
    "2E": ("CRAFTER", "Crafter 1 (2006-2016)"), "7L": ("TOUAREG", "Touareg 1 (2002-2010)"),
    "7P": ("TOUAREG", "Touareg 2 (2010-2018)"), "1F": ("EOS", "Eos (2006-2015)"), "13": ("SCIROCCO", "Scirocco 3 (2008-2017)"),
    "7N": ("SHARAN", "Sharan 2 / Alhambra 2 (2010-)"), "5C": ("BEETLE", "Beetle (2011-2019)"), "AA": ("UP", "up! (2011-)"),
    # Audi
    "8X": ("A1", "A1 (2010-2018)"), "8L": ("A3", "A3 8L (1996-2003)"), "8P": ("A3", "A3 8P (2003-2013)"),
    "8V": ("A3", "A3 8V (2012-2020)"), "8Y": ("A3", "A3 8Y (2020-)"), "8D": ("A4", "A4 B5 (1994-2001)"),
    "8E": ("A4", "A4 B6/B7 (2000-2008)"), "8K": ("A4", "A4 B8 (2007-2015)"), "8W": ("A4", "A4 B9 (2015-)"),
    "8T": ("A5", "A5 (2007-2016)"), "4B": ("A6", "A6 C5 (1997-2004)"), "4F": ("A6", "A6 C6 (2004-2011)"),
    "4G": ("A6", "A6 C7 (2011-2018)"), "4E": ("A8", "A8 D3 (2002-2010)"), "4H": ("A8", "A8 D4 (2010-2017)"),
    "GA": ("Q2", "Q2 (2016-)"), "8U": ("Q3", "Q3 (2011-2018)"), "8R": ("Q5", "Q5 (2008-2017)"), "FY": ("Q5", "Q5 2 (2016-)"),
    "4L": ("Q7", "Q7 (2005-2015)"), "4M": ("Q7", "Q7 2 (2015-)"), "8N": ("TT", "TT 1 (1998-2006)"),
    "8J": ("TT", "TT 2 (2006-2014)"), "FV": ("TT", "TT 3 (2014-)"),
    # Seat
    "6L": ("IBIZA", "Ibiza 3 (2002-2008)"), "6J": ("IBIZA", "Ibiza 4 (2008-2017)"), "KJ": ("IBIZA", "Ibiza 5 (2017-)"),
    "1M": ("LEON", "Leon 1 (1999-2005)"), "1P": ("LEON", "Leon 2 (2005-2012)"), "5F": ("LEON", "Leon 3 (2012-2020)"),
    "KL": ("LEON", "Leon 4 (2020-)"), "5P": ("ALTEA", "Altea / Toledo 3 (2004-2015)"),
    # Skoda
    "1Z": ("OCTAVIA", "Octavia 2 (2004-2013)"), "5E": ("OCTAVIA", "Octavia 3 (2013-2020)"),
    "6Y": ("FABIA", "Fabia 1 (1999-2007)"), "5J": ("FABIA", "Fabia 2 / Roomster (2007-2014)"),
    "NJ": ("FABIA", "Fabia 3 (2014-2021)"), "3U": ("SUPERB", "Superb 1 (2001-2008)"),
    "3T": ("SUPERB", "Superb 2 (2008-2015)"), "3V": ("SUPERB", "Superb 3 (2015-)"), "5L": ("YETI", "Yeti (2009-2017)"),
    "NH": ("RAPID", "Rapid (2012-2019)"), "NS": ("KODIAQ", "Kodiaq (2016-)"),
}
VIN_FIAT = {
    # Alfa Romeo
    "937": ("GT", "147 ou GT (plate-forme 937)"), "932": ("156", "156 (1997-2007)"), "936": ("166", "166 (1998-2007)"),
    "916": ("GTV", "GTV / Spider 916 (1995-2005)"), "939": ("159", "159 / Brera / Spider 939 (2005-2011)"),
    "940": ("GIULIETTA", "Giulietta (2010-2020)"), "955": ("MITO", "MiTo (2008-2018)"),
    "952": ("GIULIA", "Giulia (2016-)"), "949": ("STELVIO", "Stelvio (2017-)"),
    # Lancia
    "844": ("DELTA", "Delta 3 (2008-2014)"), "843": ("YPSILON", "Ypsilon 843 (2003-2011)"),
    "846": ("YPSILON", "Ypsilon 846 (2011-)"), "841": ("THESIS", "Thesis (2002-2009)"),
    "839": ("LYBRA", "Lybra (1999-2005)"), "350": ("MUSA", "Musa / Idea (2003-2012)"),
    # Fiat
    "188": ("PUNTO", "Punto 2 (1999-2010)"), "199": ("GRANDE PUNTO", "Grande Punto / Punto Evo / Punto (2005-2018)"),
    "198": ("BRAVO", "Bravo 2 (2007-2014)"), "192": ("STILO", "Stilo (2001-2008)"), "223": ("DOBLO", "Doblo 1 (2000-2010)"),
    "263": ("DOBLO", "Doblo 2 (2010-2022)"), "169": ("PANDA", "Panda 2 (2003-2012)"), "319": ("PANDA", "Panda 3 (2012-)"),
    "312": ("500", "500 (2007-)"), "334": ("500L", "500L (2012-)"), "186": ("MULTIPLA", "Multipla (1998-2010)"),
    "194": ("CROMA", "Croma 2 (2005-2011)"), "225": ("FIORINO", "Fiorino / Qubo (2007-)"), "356": ("TIPO", "Tipo (2015-)"),
    "250": ("DUCATO", "Ducato 3 (2006-2014)"), "290": ("DUCATO", "Ducato (2014-)"),
}
VIN_FIAT_MARQUE = {("ZFA", "350"): ("IDEA", "Idea (2003-2012)")}       # même projet, autre marque
# Le 10e caractère n'est une année fiable que chez VAG (et les VIN nord-américains) ; Fiat, PSA, Renault, Mercedes…
# ne l'utilisent pas ainsi en Europe : on ne s'en sert donc pas pour eux.
ANNEE_FIABLE = {"VOLKSWAGEN", "AUDI", "SEAT", "SKODA", "PORSCHE"}
ANNEES = dict(zip("ABCDEFGHJKLMNPRSTVWXY123456789", list(range(2010, 2031)) + list(range(2001, 2010))))
VIN_RE = re.compile(rb"(?<![A-Z0-9])([A-HJ-NPR-Z0-9]{17})(?![A-Z0-9])")


def vins(data):
    """VIN plausibles présents dans le fichier (souvent dans l'EEPROM ; parfois dans la flash d'un EDC17/MED17)."""
    out = []
    for m in VIN_RE.finditer(data):
        v = m.group(1).decode()
        if v[:3] in WMI and re.search(r"\d", v[9:]) and len(set(v)) > 5 and v not in out:
            out.append(v)
    return out[:3]


def decoder_vin(v):
    """Hors ligne : constructeur (WMI), modèle et génération (VAG, groupe Fiat), année (VAG et VIN américains)."""
    marque = WMI.get(v[:3])
    out = {"marque": marque} if marque else {}
    if marque in ("VOLKSWAGEN", "AUDI", "SEAT", "SKODA") and v[6:8] in VIN_VAG:
        out["modele"], out["generation"] = VIN_VAG[v[6:8]]
    elif v[:3] in ("ZAR", "ZLA", "ZFA") and v[3:6] in VIN_FIAT:
        out["modele"], out["generation"] = VIN_FIAT_MARQUE.get((v[:3], v[3:6])) or VIN_FIAT[v[3:6]]
        if v[3:6] == "937":
            out["modele_doute"] = "147 ou GT"     # même plate-forme : Internet / le fichier tranchent
    if (marque in ANNEE_FIABLE or v[0] in "12345") and v[9] in ANNEES:
        out["annee"] = ANNEES[v[9]]
    return out


def nhtsa(vin, log=print):
    """Décodeur officiel NHTSA vPIC (gratuit, sans clé). Complet pour les VIN américains ; pour les européens il donne
    au moins la marque, souvent le modèle, l'année, la cylindrée et le carburant. Réponse gardée en cache."""
    import requests
    try:
        r = requests.get(f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}", params={"format": "json"},
                         timeout=(5, 20))
        d = (r.json().get("Results") or [{}])[0]
    except Exception:  # noqa
        return {}
    out = {}
    if d.get("Make"):
        out["marque"] = d["Make"].upper()
        for m in MARQUES:                     # « MERCEDES-BENZ » → « MERCEDES », etc.
            if re.search(MARQUES[m][0], out["marque"], re.I):
                out["marque"] = m
                break
    if d.get("Model"):
        out["modele"] = d["Model"].upper()
    if str(d.get("ModelYear") or "").isdigit():
        out["annee"] = int(d["ModelYear"])
    try:
        if d.get("DisplacementCC"):
            out["cylindree"] = int(round(float(d["DisplacementCC"]) / 100.0) * 100)
        elif d.get("DisplacementL"):
            out["cylindree"] = int(round(float(d["DisplacementL"]) * 10) * 100)
        if d.get("EngineKW"):
            out["puissance"] = int(round(float(d["EngineKW"]) * 1.36))
        elif d.get("EngineHP"):
            out["puissance"] = int(round(float(d["EngineHP"]) * 1.014))
    except ValueError:
        pass
    carb = (d.get("FuelTypePrimary") or "").lower()
    if carb:
        out["carburant"] = "diesel" if "diesel" in carb else ("essence" if "gasoline" in carb else None)
    if d.get("EngineModel"):
        out["code_moteur"] = d["EngineModel"]
    if out:
        log(f"VIN {vin} (NHTSA) : " + ", ".join(f"{k} {v}" for k, v in out.items() if v))
    return out


def deduire(data, nom_fichier="", ident=None, sw=None, profil_nom="", moteur_profil=None, internet=True, log=print):
    """Vote des indices. Renvoie {marque, modele, moteur, cylindree, puissance, carburant, famille, confiance, sources}."""
    ident = ident or {}
    fams = ident.get("familles") or []
    famille = fams[0]["famille"] if fams else ""
    if not famille:
        f = re.search(r"(EDC1[67]\w*|MED\w+|ME7[.\w]*|SID\w+|PCR[\d.]+|MJD\w+|DCM[\d.]+)", ident.get("verdict", ""), re.I)
        famille = f.group(1) if f else ""
    materiel = (ident.get("materiel_bosch") or [None])[0]
    cle = sw or (Path(nom_fichier).stem if nom_fichier else "")
    connu = _cache().get(cle) if cle else None
    if connu and (connu.get("manuel") or connu.get("internet_essaye") or not internet):
        return connu

    votes = defaultdict(lambda: defaultdict(float))
    sources = set()

    def voter(ind, poids, source):
        if ind:
            sources.add(source)
        for k, v in ind.items():
            votes[k][v] += poids

    if profil_nom and not profil_nom.lower().startswith("profil à compléter"):
        voter(indices_texte(profil_nom), 5, "profil")
    if moteur_profil:
        if moteur_profil.get("cylindree_cm3"):
            votes["cylindree"][int(round(moteur_profil["cylindree_cm3"] / 100.0) * 100)] += 3
        if moteur_profil.get("puissance_origine_ch"):
            votes["puissance"][int(moteur_profil["puissance_origine_ch"])] += 4
    for s in _chaines(data):
        voter(indices_texte(s), 3, "fichier")
    vin_trouves = vins(data)
    vin_nhtsa = {}
    if internet and vin_trouves:            # décodage officiel NHTSA : marque, modèle, année, cylindrée…
        vin_nhtsa = nhtsa(vin_trouves[0], log)
        if vin_nhtsa:
            sources.add("VIN NHTSA")
            if vin_nhtsa.get("marque"):
                votes["marque"][vin_nhtsa["marque"]] += 6
            if vin_nhtsa.get("modele"):
                votes["modele"][vin_nhtsa["modele"]] += 4
            for k in ("cylindree", "puissance"):
                if vin_nhtsa.get(k):
                    votes[k][vin_nhtsa[k]] += 2
    for v in vin_trouves:                   # le VIN donne la marque à coup sûr (et souvent le modèle, l'année)
        d = decoder_vin(v)
        voter({k: d[k] for k in ("marque", "modele") if k in d and not (k == "modele" and d.get("modele_doute"))}, 6, "VIN")
    for c in _biblio(sw, famille):
        p = Path(c)
        voter(indices_texte(" ".join([p.parent.parent.name, p.parent.name, p.stem])), 1, "bibliothèque")
    if nom_fichier:
        voter(indices_texte(Path(nom_fichier).stem), 2, "nom du fichier")
    try:                                     # ce que la communauté sait de ce numéro de logiciel
        from .communaute import vehicule_logiciel
        cv = vehicule_logiciel(sw)
        if cv.get("marque"):
            voter({k: cv[k] for k in ("marque", "modele", "moteur") if cv.get(k)}, 4, "communauté")
            if cv.get("puissance"):
                votes["puissance"][int(cv["puissance"])] += 2
    except Exception:  # noqa
        pass
    web_ok = False
    refs = [r_ for r_ in ident.get("refs_constructeur") or [] if re.match(r"0\w{2}906|55\d{6}|51\d{6}", r_)]
    if internet and (sw or materiel or refs):
        for t in _web(sw, materiel, famille, log, refs[0] if refs else None,
                      vin_trouves[0] if vin_trouves else None):
            voter(indices_texte(t), 1.5, "Internet")
            web_ok = True

    def meilleur(k):
        d = votes.get(k)
        return max(d.items(), key=lambda kv: kv[1])[0] if d else None

    marque = meilleur("marque")
    modele = None
    if marque:                       # le modèle doit appartenir à la marque retenue
        ok = set(MARQUES.get(marque, (None, []))[1]) | {mo for _, (ma, mo) in MODELE_SEUL.items() if ma == marque}
        d = {m: v for m, v in (votes.get("modele") or {}).items() if m in ok}
        modele = max(d.items(), key=lambda kv: kv[1])[0] if d else None
    total = sum((votes.get("marque") or {}).values()) or 1
    r = {"marque": marque, "modele": modele, "moteur": meilleur("moteur"), "cylindree": meilleur("cylindree"),
         "puissance": meilleur("puissance"), "famille": famille.upper(),
         "carburant": "diesel" if ECUS_DIESEL.search(famille or ident.get("verdict", "")) else
                      ("essence" if re.search(r"MED|ME7|MEV|SIMOS|IAW|MT\d", famille or "", re.I) else None),
         "confiance": round((votes["marque"][marque] / total) if marque else 0, 2),
         "sources": sorted(sources), "internet": web_ok, "internet_essaye": internet,
         "vin": vin_trouves[0] if vin_trouves else None,
         "annee": vin_nhtsa.get("annee") or (decoder_vin(vin_trouves[0]).get("annee") if vin_trouves else None),
         "code_moteur": vin_nhtsa.get("code_moteur"),
         "generation": decoder_vin(vin_trouves[0]).get("generation") if vin_trouves else None}
    if m := re.match(r"\s*([0-8])[.,](\d)(?!\d)", r["moteur"] or ""):        # « 1.2 essence » : la cylindrée par défaut du profil ne compte pas
        r["cylindree"] = int(m.group(1)) * 1000 + int(m.group(2)) * 100
    if cle and (marque or internet):
        _garder(cle, r)
    return r


def resume(v):
    if not v or not v.get("marque"):
        return "non trouvé (indique-le dans l'onglet Profil)"
    t = " ".join(x for x in [v["marque"].title(), v.get("modele") or "", v.get("moteur") or
                             (f"{v['cylindree'] / 1000:.1f}" if v.get("cylindree") else "")] if x)
    if v.get("puissance"):
        t += f" {v['puissance']} ch"
    if v.get("famille"):
        t += f" — {v['famille']}"
    if v.get("generation"):
        t += f" — {v['generation']}"
    if v.get("vin"):
        t += f" — VIN {v['vin']}" + (f" ({v['annee']})" if v.get("annee") else "")
    return f"{t} — sources : {', '.join(v.get('sources') or []) or '?'}"


def renseigner(cle, marque, modele="", moteur="", puissance=None, famille=""):
    """Ce que l'utilisateur indique lui-même : prioritaire sur tous les indices, gardé pour ce logiciel."""
    marque = (marque or "").strip().upper()
    for m in MARQUES:                     # « alfa » → « ALFA ROMEO », « vw » → « VOLKSWAGEN »
        if re.search(MARQUES[m][0], marque, re.I):
            marque = m
            break
    ind = indices_texte(moteur or "")
    v = {"marque": marque or None, "modele": (modele or "").strip().upper() or None,
         "moteur": (moteur or "").strip() or None, "cylindree": ind.get("cylindree"),
         "puissance": int(puissance) if str(puissance or "").strip().isdigit() else ind.get("puissance"),
         "famille": (famille or "").upper(), "carburant": None, "confiance": 1.0, "sources": ["toi"],
         "internet": False, "internet_essaye": True, "manuel": True, "vin": None, "annee": None}
    if cle:
        _garder(cle, v)
    return v
