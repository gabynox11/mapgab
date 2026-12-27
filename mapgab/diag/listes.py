"""Listes de codes par marque, lues UNE fois sur Internet puis gardées sur ce PC (bibliotheque/listes_codes.json, jamais publié) :
ensuite la recherche est immédiate et marche sans connexion. Une page par marque, espacées, relues tous les quatre mois au plus."""
import datetime as dt
import json
import re
import threading
import time

from . import anglais
from .defauts import GROUPES, groupe, sans_accent

GARDE_J = 120
CARDIAG = "https://www.cardiag.me/codes-defauts-obd2/{m}/"
GERRIT = "https://www.gerritspeek.nl/obd/dtc_{m}.html"
FORUM = "https://www.forum-peugeot.com/Forum/threads/pour-ceux-que-cela-int%C3%A9resse-voici-tous-les-codes-erreurs-de-peugeot-citro%C3%8Bn.128875/"
# groupe -> [(site, marque, adresse, langue, secours)] ; secours = traduction approximative, utilisée seulement si rien d'autre ne connaît le code
SOURCES = {}
for _g, _l in {"RENAULT": ["renault"], "PSA": ["peugeot", "citroen"], "VAG": ["volkswagen", "audi", "seat-skoda"], "BMW": ["bmw"], "FORD": ["ford"], "OPEL": ["opel"], "FIAT": ["alfa-romeo", "fiat"],
               "TOYOTA": ["toyota"], "NISSAN": ["nissan"], "VOLVO": ["volvo"], "JAGUAR": ["land-rover"]}.items():
    SOURCES.setdefault(_g, []).extend(("cardiag.me", m, CARDIAG.format(m=m), "fr", False) for m in _l)
# écartées après lecture : Peugeot, Citroën et Mercedes de gerritspeek.nl, mélangées avec des codes Ford
for _g, _l in {"FIAT": ["fiat"], "OPEL": ["opel"], "VOLVO": ["volvo"], "BMW": ["bmw", "mini"], "FORD": ["ford"], "NISSAN": ["nissan"], "TOYOTA": ["toyota"], "MAZDA": ["mazda"], "HONDA": ["honda"],
               "KIA": ["kia", "hyundai"], "MITSUBISHI": ["mitsubishi"], "SUZUKI": ["suzuki"], "SUBARU": ["subaru"], "JAGUAR": ["landrover", "jaguar"]}.items():
    SOURCES.setdefault(_g, []).extend(("gerritspeek.nl", m, GERRIT.format(m=m), "en", False) for m in _l)
SOURCES["PSA"].append(("forum-peugeot.com", "peugeot citroen", FORUM, "fr", True))
# modèle -> marque dans un groupe
MODELES = {"alfa-romeo": r"\b(gt|gtv|spider|brera|mito|giulietta|giulia|stelvio|tonale|14[567]|15[569]|166)\b", "fiat": r"\b(punto|panda|500\w?|bravo|stilo|doblo|ducato|tipo|croma|idea|multipla|fiorino|qubo|scudo)\b",
           "volkswagen": r"\b(golf|polo|passat|touran|tiguan|caddy|transporter|t[456]|up|sharan|touareg|scirocco|jetta)\b", "audi": r"\b(a[1-8]|q[2-8]|tt|s[3-8]|rs\d)\b", "seat-skoda": r"\b(ibiza|leon|altea|toledo|ateca|arona|octavia|fabia|superb|yeti|kodiaq|rapid)\b",
           "peugeot": r"\b([1-8]0[0-9]|[2345]008|partner|expert|boxer)\b", "citroen": r"\b(c[1-8]|xsara|saxo|berlingo|jumpy|jumper|ds\d|xantia)\b", "mini": r"\b(cooper|mini|one)\b"}
MODELES["landrover"] = MODELES["land-rover"] = r"\b(range|discovery|freelander|defender|evoque|velar)\b"
_ANGLAIS = re.compile(r"\b(sensor|valve|switch|malfunction|pressure|fuel|engine|voltage|bank|throttle|speed|heater|relay|pump|low|high|open|short|shift|solenoid|cylinder|coolant|control|exhaust|intake)\b", re.I)
_verrou, _echecs = threading.Lock(), {}
_cache = {"cle": None, "d": {}, "index": {}, "vue": {}}
ETAT = {"en_cours": False, "fait": 0, "total": 0, "marque": ""}


def en_anglais(t):
    return bool(_ANGLAIS.search(t)) and not re.search(r"[éèêàâùçôî]|\b(de|du|des|la|le|les|au|sur|haute?|basse?)\b|\bd'", t, re.I)


def chemin():
    from . import codes_web
    return codes_web.MEMOIRE.with_name("listes_codes.json")


def _lire():
    f = chemin()
    try:
        cle = (str(f), f.stat().st_mtime_ns)
    except OSError:
        cle = (str(f), 0)
    if _cache["cle"] != cle:
        try:
            d = json.loads(f.read_text(encoding="utf-8")) if cle[1] else {}
        except (OSError, ValueError):
            d = {}
        _cache.update(cle=cle, d=d if isinstance(d, dict) else {}, index={}, vue={})
    return _cache["d"]


def extraire(texte, langue, systeme):
    """Lignes « P1001 libellé » d'une page de liste -> {code: [[français, système, texte d'origine]]}"""
    out = {}
    for c, l in re.findall(r"(?m)^[^\w\n]*(?:Peugeot ?/ ?Citro[eë]n\s+)?([PCBU][0-3][0-9A-F]{3})\s*[:\-–]?\s+([^\n]{3,200})$", texte):
        l = re.sub(r"\s+", " ", l).strip(" .;,-")
        if re.match(r"(?i)r[ée]serv|non utilis|not used|\W*$|t/m|zijn |is fabrikant", l):
            continue
        if langue == "en" or en_anglais(l):
            fr, s, en = anglais.francais(l)
            x = [fr or f"Définition en anglais seulement : « {en} »", s, en]
        else:
            x = [l[0].upper() + l[1:], systeme(l) or "GEN", ""]
        if x[0] not in [y[0] for y in out.setdefault(c, [])] and len(out[c]) < 3:
            out[c].append(x)
    return out


def a_prendre(groupes=None):
    d, ici = _lire(), dt.date.today()
    l = []
    for g in groupes or SOURCES:
        for s in SOURCES.get(g, []):
            e = d.get(s[2])
            vieux = not e or (ici - dt.date.fromisoformat(e["date"])).days > GARDE_J
            if vieux and time.time() - _echecs.get(s[2], 0) > 600:
                l.append(s)
    return l


def prendre(groupes=None, web=None, pause=0.7):
    """Lit les listes manquantes. Une page qui ne répond pas est laissée de côté dix minutes ; l'ancienne version reste."""
    from .codes_web import systeme
    if web is None:
        from .. import web
    n, pannes = 0, 0
    for i, (site, m, u, langue, _) in enumerate(a_prendre(groupes)):
        if pannes >= 4:                          # pas d'Internet : inutile d'insister
            break
        if i:
            time.sleep(pause)
        ETAT["marque"] = m
        p = web.lire_page(u, 0, 3_000_000)
        codes = extraire(p["texte"], langue, systeme) if isinstance(p, dict) and p.get("texte") else {}
        ETAT["fait"] += 1
        if len(codes) < 5:                       # page changée, refusée ou injoignable
            _echecs[u] = time.time()
            pannes += 1
            continue
        pannes = 0
        with _verrou:
            d = {**_lire(), u: {"site": site, "marque": m, "date": f"{dt.date.today()}", "codes": codes}}
            f = chemin()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            tmp.replace(f)
        n += 1
    return n


def en_fond(premier="", log=lambda *a: None):
    """Toutes les marques, celle qui est choisie d'abord, sans bloquer l'écran."""
    g = groupe(premier)
    ordre = ([g] if g in SOURCES else []) + [x for x in SOURCES if x != g]
    with _verrou:
        reste = len(a_prendre(ordre))
        if ETAT["en_cours"] or not reste:
            return False
        ETAT.update(en_cours=True, fait=0, total=reste)

    def tourne():
        try:
            n = prendre(ordre)
            if n:
                log(f"Codes défaut : {n} liste(s) de marque enregistrée(s) sur ce PC. {format(nombre(), ',').replace(',', ' ')} codes de marque prêts, même sans Internet")
        except Exception as e:  # noqa
            log(f"Listes de codes : lecture interrompue ({e})")
        finally:
            ETAT["en_cours"] = False
    threading.Thread(target=tourne, daemon=True).start()
    return True


def prets(grp):
    """Sites dont la liste de ce groupe est enregistrée."""
    d = _lire()
    return {s[0] for s in SOURCES.get(grp, []) if s[2] in d}


def _ordre(grp, marque, modele):
    dit = sans_accent(f"{'' if str(marque).upper() in GROUPES else marque} {modele}")      # « FIAT » = tout le groupe Alfa / Fiat / Lancia
    note = lambda m: any(x in dit for x in m.replace("-", " ").split()) * 2 + bool(re.search(MODELES.get(m, r"$^"), dit))
    return sorted(SOURCES.get(grp, []), key=lambda s: -note(s[1]))


def definitions(code, grp, marque="", modele=""):
    """Définitions des listes enregistrées, une marque par site (la plus précise d'abord), au format de codes_web.analyser."""
    d, out, vus, c = _lire(), [], set(), code[:5].upper()
    for secours in (False, True):
        for site, m, u, _, sec in _ordre(grp, marque, modele):
            if sec != secours or site in vus or u not in d or c not in d[u]["codes"]:
                continue
            vus.add(site)
            for i, (fr, s, en) in enumerate(d[u]["codes"][c]):
                out.append({"titre": "", "url": f"{u}#{c}" + (f"-{i + 1}" if i else ""), "extrait": "", "definition": fr, "systeme": s, "origine": en, "brut": fr.startswith("Définition en anglais")})
        if any(not x["brut"] for x in out):
            break
    return [x for x in out if not x["brut"]] or out


def index(grp):
    """{code: (libellé, système)} de toutes les listes du groupe, français d'abord."""
    d = _lire()
    if grp not in _cache["index"]:
        i = {}
        for s in sorted(SOURCES.get(grp, []), key=lambda s: (s[4], s[3] != "fr")):
            for c, l in d.get(s[2], {}).get("codes", {}).items():
                if c not in i or (i[c][0].startswith("Définition en anglais") and not l[0][0].startswith("Définition en anglais")):
                    i[c] = (l[0][0], l[0][1])
        _cache["index"][grp] = i
    return _cache["index"][grp]


def nombre():
    return sum(len(index(g)) for g in SOURCES)


NOMS = {**anglais.NOMS, "CHAUFADD": "Chauffage additionnel", "BODY": "Carrosserie", "HABIT": "Habitacle", "AIRBAG": "Airbags", "ABS": "ABS", "LIGHT": "Éclairage", "SUSP": "Suspension", "TPMS": "Pression des pneus",
        "MULTIM": "Radio / écran", "CAMERA": "Caméras et radars", "SEATBELT": "Ceintures", "SEATOCC": "Sièges", "PARKBRK": "Frein de stationnement", "ADBLUE": "AdBlue", "NOX": "Sonde NOx", "SOOT": "Capteur de suie",
        "HVMOT": "Moteur électrique", "HVCHG": "Recharge", "HVISO": "Isolement haute tension", "HYBSYS": "Système hybride", "TRANS": "Boîte de vitesses", "PCV": "Vapeurs d'huile", "GRILLE": "Volets de calandre",
        "STOPSTART": "Stop & Start", "ALTFUEL": "GPL / GNV", "PEDPROT": "Protection piétons", "FUELCELL": "Pile à combustible", "PTO": "Prise de force", "SOFTW": "Logiciels", "CYLPRES": "Pression cylindre", "GEN": "Autres"}
FAMILLES = [("Carburant et injection", ["INJ", "REGP", "RAIL", "PUMP", "FUELPUMP", "FUELT", "FUELLVL", "FUELTRIM", "WATER", "ALTFUEL", "EVAP"]), ("Air et turbo", ["MAF", "MAP", "IAT", "BARO", "TURBO", "BOOST_HI", "BOOST_LO", "SWIRL", "THROTTLE", "TPS", "IDLE"]),
            ("Allumage et préchauffage", ["COIL", "MISFIRE", "KNOCK", "GLOW"]), ("Régime et distribution", ["CRANK", "CAM", "SYNC", "VVT", "CYLDEACT", "CYLPRES"]), ("Antipollution", ["EGR", "DPF", "O2", "O2H", "CAT", "EGT", "ADBLUE", "NOX", "SOOT", "AIRSEC", "PCV", "EXHVALVE"]),
            ("Refroidissement et huile", ["ECT", "THERMO", "FAN", "COOLPUMP", "OILP", "OILT", "GRILLE"]), ("Électricité et calculateur", ["VOLT", "ALT", "STARTER", "ECU", "REF", "IGNSW", "CAN", "IMMO", "LAMPE", "SOFTW", "STOPSTART"]),
            ("Boîte et transmission", ["SHIFT", "TRANS", "GEARPOS", "GEARSPD", "TCC", "AWD", "CLUTCH", "TORQUE"]), ("Freins, direction, châssis", ["ABS", "BRAKE", "BRAKEP", "WHEELSPD", "VSS", "PARKBRK", "STEER", "SUSP", "ACCEL", "TPMS", "CRUISE"]),
            ("Habitacle et sécurité", ["AIRBAG", "SEATBELT", "SEATOCC", "PEDPROT", "AC", "CLIM", "CHAUFADD", "HABIT", "BODY", "LIGHT", "MULTIM", "CAMERA"]), ("Hybride et électrique", ["HVBAT", "HVMOT", "HVCHG", "HVISO", "HYBSYS", "FUELCELL"])]
_FAM = {k: i for i, (_, l) in enumerate(FAMILLES) for k in l}


def explorer(base, marque="", famille=-1, q="", maxi=60, debut=0):
    """Codes rangés par famille. Sans marque : les codes communs. q : début de code (« P13 ») ou mots."""
    grp = groupe(marque)
    _lire()
    cle = (grp, len(index(grp)) if grp else 0)
    if cle not in _cache["vue"]:
        src = {c: (v[0], v[1]) for c, v in base.codes.items()} if not grp else {**index(grp), **{c: (v[0], v[1]) for c, v in (base.m.get(grp) or {}).items() if v[0] and c not in index(grp)}}
        _cache["vue"][cle] = [(c, l, s, sans_accent(l), _FAM.get(s, len(FAMILLES))) for c, (l, s) in sorted(src.items())]
    vue, t = _cache["vue"][cle], str(q or "").strip()
    if re.fullmatch(r"[PCBUpcbu][0-9A-Fa-f]{0,4}", t):
        vue = [x for x in vue if x[0].startswith(t.upper())]
    elif t:
        mots = [m.rstrip("s") if len(m) > 4 else m for m in re.findall(r"[a-z0-9]+", sans_accent(t)) if len(m) > 1]
        vue = [x for x in vue if all(m in x[3] for m in mots)]
    compte = {}
    for x in vue:
        compte[x[4]] = compte.get(x[4], 0) + 1
    if famille >= 0:
        vue = [x for x in vue if x[4] == famille]
    return {"total": len(vue), "familles": [{"n": i, "nom": n, "codes": compte.get(i, 0)} for i, n in enumerate([f[0] for f in FAMILLES] + ["Autres"])],
            "codes": [{"code": x[0], "libelle": x[1], "systeme": NOMS.get(x[2], "Autres")} for x in vue[debut:debut + maxi]]}
