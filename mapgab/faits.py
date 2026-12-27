"""Réponses sûres tirées des bases de MapGab, sans faire travailler l'IA (donc sans invention possible).

Une question passe ici avant l'IA :
  calculs (puissance/couple, lambda, conversions, air nécessaire…), codes défaut (543 fiches), numéros Bosch,
  calculateur d'un véhicule, fiche technique d'un moteur (31 000 versions), contenu de la bibliothèque.
Règle : une fonction ne répond que si elle a compris TOUTE la question ; sinon elle renvoie None, et ce qu'elle sait
est seulement joint à l'IA comme données (contexte())."""
import csv
import json
import re
from collections import Counter, OrderedDict
from pathlib import Path

from . import qr

RACINE = Path(__file__).resolve().parent.parent
TABLE_ECU = Path(__file__).resolve().parent / "diag" / "donnees" / "calculateurs_vehicules.json"
DTC = Path(__file__).resolve().parent / "diag" / "donnees" / "dtc_fr.json"
NUMEROS = RACINE / "savoir" / "donnees" / "base_calculateurs_vagedcsuite.json"
SURE, PROBABLE, INCONNU = "verifiee", "probable", "inconnu"
_C = {}


def _json(cle, f):
    if cle not in _C:
        try:
            _C[cle] = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _C[cle] = {}
    return _C[cle]


def _rep(r, niveau=SURE, sources=()):
    return {"r": r, "niveau": niveau, "sources": list(sources), "q": [""]}


def _n(x, d=0):
    """Nombre à la française : 1 234,5"""
    s = f"{x:,.{d}f}".replace(",", " ").replace(".", ",")
    return s


# ---------------------------------------------------------------------------------------------- calculs
_NB = r"(\d+(?:[.,]\d+)?)"


def _f(s):
    return float(s.replace(",", "."))


def _val(t, unite):
    m = re.search(_NB + r"\s*(?:" + unite + r")\b", t)
    return _f(m[1]) if m else None


# une question de calcul demande un résultat ; sans un de ces mots, les nombres sont seulement un contexte
_DEMANDE = re.compile(r"combien|calcul|convert|conversion|\bfait\b|donne|\bca fait\b|=|\ben (ch|cv|kw|bar|psi|nm|mbar|chevaux)\b|quel(le)?s? (puissance|couple|lambda)")


def calcul(question, force=False):
    t = qr._sans_accent(question).replace("’", "'")
    t = re.sub(r"(?<=\d) (?=\d{3}\b)", "", t)
    lamb = "lambda" in t and "mg" in t
    if not force and not lamb and not _DEMANDE.search(t):
        return None
    ch, kw = _val(t, r"ch|cv|chevaux|hp"), _val(t, r"kw")
    nm = _val(t, r"nm|n\.m|newton ?metres?")
    tr = _val(t, r"tr/?min|trs?|tours?(?:/min)?|rpm")
    air, mg = None, None
    m = re.search(_NB + r"\s*mg(?:/c\w*)?\s*(?:d ?'?\s*)?air\b", t) or re.search(r"\bair\b\s*(?:est|mesure|reel|=|:|de|a|\s)*" + _NB + r"\s*mg", t)
    if m:
        air = _f(m[1])
    m = re.search(_NB + r"\s*mg(?:/c\w*)?\s*(?:de |d')?\s*(?:gazole|gasoil|carburant|injecte|de quantite)", t) or re.search(r"\b(?:quantite|iq|gazole|gasoil)\b\s*(?:injectee?|est|=|:|de|a|\s)*" + _NB + r"\s*mg", t)
    if m:
        mg = _f(m[1])
    src = ["calcul fait par MapGab"]
    # lambda diesel
    if air and mg:
        l = round(air / (mg * 14.5), 2)
        if not 0.5 <= l <= 15:                  # valeurs impossibles : question mal comprise, on ne répond pas
            return None
        avis = ("propre" if l >= 1.3 else "légère fumée possible" if l >= 1.2 else
                "limite : fumée probable" if l >= 1.15 else "trop riche : fumée noire et températures élevées")
        return _rep(f"Lambda = {_n(air)} ÷ ({_n(mg, 1)} × 14,5) = **{_n(l, 2)}** → {avis}.\n"
                    "(formule diesel : air en mg/coup ÷ (gazole en mg/coup × 14,5))", SURE, src)
    # air nécessaire pour une quantité de gazole
    if mg and not air and re.search(r"\bair\b", t):
        return _rep(f"Pour brûler {_n(mg, 1)} mg de gazole par coup : {_n(mg * 14.5 * 1.3)} mg d'air pour lambda 1,3 (propre), "
                    f"{_n(mg * 14.5 * 1.2)} mg pour lambda 1,2 (limite de fumée).", SURE, src)
    if nm and tr and not (ch or kw):
        p = nm * tr / 9549.3
        return _rep(f"{_n(nm)} Nm à {_n(tr)} tr/min = **{_n(p * 1.35962)} ch** ({_n(p, 1)} kW).\n"
                    "Formule : ch = Nm × tr/min ÷ 7024.", SURE, src)
    if (ch or kw) and tr and not nm:
        k = kw or ch / 1.35962
        return _rep(f"{_n(ch or kw * 1.35962)} ch à {_n(tr)} tr/min = **{_n(k * 9549.3 / tr)} Nm** à ce régime.\n"
                    "Formule : Nm = ch × 7024 ÷ tr/min. Attention : le couple maxi du moteur est en général plus bas en régime, donc plus élevé.",
                    SURE, src)
    seuls = len(re.findall(r"\d+(?:[.,]\d+)?", t)) == 1
    if seuls and kw and re.search(r"\bch\b|\bcv\b|chevaux", t):
        return _rep(f"{_n(kw, 1)} kW = **{_n(kw * 1.35962)} ch**.", SURE, src)
    if seuls and ch and "kw" in t:
        return _rep(f"{_n(ch)} ch = **{_n(ch / 1.35962, 1)} kW**.", SURE, src)
    bar, psi, mb = _val(t, r"bars?"), _val(t, r"psi"), _val(t, r"mbar|hpa")
    if seuls and bar and "psi" in t:
        return _rep(f"{_n(bar, 2)} bar = **{_n(bar * 14.5038, 1)} psi**.", SURE, src)
    if seuls and psi and "bar" in t:
        return _rep(f"{_n(psi, 1)} psi = **{_n(psi / 14.5038, 2)} bar**.", SURE, src)
    if seuls and mb and re.search(r"\bbar\b", t):
        return _rep(f"{_n(mb)} mbar = **{_n(mb / 1000, 2)} bar**. Si c'est une pression absolue (cartes Bosch), enlève environ "
                    f"1 bar d'atmosphère : {_n(mb / 1000 - 1.013, 2)} bar relatif, ce qu'affiche un manomètre.", SURE, src)
    # rapport de pression
    if re.search(r"rapport de pression", t) and (bar or mb):
        a = mb / 1000 if mb else bar
        absolu = bool(mb) or "absolu" in t
        p2 = a if absolu else a + 1.013
        return _rep(f"Rapport de pression ≈ {_n(p2, 2)} ÷ 1,0 = **{_n(p2 / 1.0, 2)}** (sortie turbo absolue ÷ entrée absolue, "
                    "avec 1,0 bar à l'entrée du compresseur, filtre compris). "
                    + ("" if absolu else f"Valeur donnée prise comme pression relative : {_n(a, 2)} bar + 1,01 bar d'atmosphère."),
                    SURE, src)
    return None


# ---------------------------------------------------------------------------------------------- codes défaut
_BASE = []


def _base():
    """Base multimarque, chargée une fois."""
    if not _BASE:
        from .diag.defauts import BaseDefauts
        _BASE.append(BaseDefauts())
    return _BASE[0]


def _fiche_code(code, long=True, marque=""):
    code = code.upper()
    e = next((x for x in qr.charger() if x["_cles"] == [code.lower()]), None)
    d = _json("dtc", DTC)
    if e:
        r = e["r"]
        c = (d.get("codes") or {}).get(code)
        if long and c and len(r) < 330:              # fiche courte : complétée par les contrôles de la base diagnostic
            C = (d.get("composants") or {}).get(c[1] or "", {})
            if C.get("travaux"):
                r += "\nContrôles, dans l'ordre :\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(C["travaux"][:4], 1))
        return r, e.get("niveau", PROBABLE), e.get("sources", [])
    f = _base().fiche(code, marque)
    if f.get("niveau") in ("sure", "probable"):
        return _texte_fiche(f, long)
    c = (d.get("codes") or {}).get(code)
    if not c:
        return None
    lib, comp, typ = (list(c) + [None, None])[:3]
    C, T = (d.get("composants") or {}).get(comp or "", {}), (d.get("types") or {}).get(typ or "", {})
    r = f"{code} : {lib}."
    if long:
        if T.get("expl"):
            r += f"\nCe que ça veut dire : {T['expl']}"
        if C.get("role"):
            r += f"\nRôle : {C['role']}"
        if C.get("causes"):
            r += "\nCauses fréquentes : " + " ; ".join(C["causes"][:4]) + "."
        tr = (T.get("travaux") or [])[:2] + (C.get("travaux") or [])[:3]
        if tr:
            r += "\nContrôles, dans l'ordre :\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(dict.fromkeys(tr), 1))
        g = (d.get("gravite") or {}).get(comp or "")
        if g:
            r += f"\nGravité : {g}"
    return r, SURE, ["base de codes défaut MapGab"]


def _texte_fiche(f, long):
    r = f"{f['code']} : {f['libelle']}."
    if f["niveau"] == "probable":
        r += f"\n{f['portee']}. {f['avertissement']}"
    if long:
        if f.get("explication"):
            r += f"\nCe que ça veut dire : {f['explication']}"
        if f.get("symptomes"):
            r += "\nCe qu'on remarque : " + " ; ".join(f["symptomes"][:4]) + "."
        cs = [f"{x['texte']} ({x['proba']})" for x in f.get("causes_classees", [])] or f.get("causes", [])
        if cs:
            r += ("\nCauses, de la plus à la moins fréquente : " if f.get("causes_classees") else "\nCauses possibles : ") + " ; ".join(cs[:5]) + "."
        if f.get("travaux"):
            r += "\nContrôles, dans l'ordre :\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(f["travaux"][:6], 1))
        if f.get("gravite"):
            r += f"\nGravité : {f['gravite']}"
    if f["niveau"] == "sure":
        return r, SURE, ["base de codes défaut MapGab (SAE J2012, OBDex)"]
    return r, PROBABLE, ["base de codes constructeur MapGab"]


def _code_inconnu(code):
    code = code.upper()
    qui = {"P": "moteur ou boîte", "C": "châssis (freins, direction)", "B": "carrosserie", "U": "réseau entre calculateurs"}[code[0]]
    if code[1] == "1" or (code[0] == "P" and code[1] == "3" and code[2] in "0123"):
        quoi = "un code propre au constructeur : son sens change d'une marque à l'autre"
    else:
        quoi = "un code normalisé, mais il n'est pas dans ma base"
    return (f"{code} : je n'ai pas sa définition et je ne l'invente pas. C'est un code {qui}, {quoi}. Il me faut le libellé "
            "affiché par la valise de la marque (Multiecuscan, VCDS, Delphi, Diagbox…), avec la marque et le moteur.")


# mots qui accompagnent un code sans changer la question
_AUTOUR_CODE = set("code defaut erreur scanner appareil lecteur donne sort trouve voyant affiche valise signifie definition ensemble plus dtc obd diag diagnostic "
                   "explication explique cause causes moi mon avoir ai aussi apparu apparait present memorise corriger resoudre reparer "
                   "regler solution probleme voiture moteur diesel essence vient sort".split())


def codes(question):
    l = list(dict.fromkeys(x.upper() for x in qr.CODE.findall(question)))
    if not l:
        return None
    reste = [m for m in qr._mots(qr.CODE.sub(" ", question)) if m not in _AUTOUR_CODE and not _mot_vehicule(m)]
    if reste:
        return None
    out, niv, src = [], SURE, []
    mots = question.lower().split()
    marque = next((_MARQUES[m] for m in mots if m in _MARQUES), "") or next((_MODELES[m][0] for m in mots if m in _MODELES), "")
    for c in l[:6]:
        f = _fiche_code(c, long=len(l) < 4, marque=marque)
        if f:
            out.append(f[0])
            niv = f[1] if f[1] != SURE else niv
            src += f[2]
        else:
            p = _base().piste(_base().fiche(c, marque), l).get("piste")
            out.append(_code_inconnu(c) + (f"\nPiste générique ({'bonne piste' if p['fiabilite'] == 'bonne' else 'piste large'}, pas la définition) : {p['texte']}\n"
                                           "Contrôles génériques :\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(p["travaux"][:5], 1)) if p else ""))
            niv = INCONNU if len(l) == 1 else PROBABLE
    conseil = _base().ensemble(l)
    if conseil:
        out.append("Par où commencer : " + conseil)
    return _rep("\n\n".join(out), niv, dict.fromkeys(src))


# ---------------------------------------------------------------------------------------------- véhicules
_MARQUES = {"vw": "volkswagen", "volkswagen": "volkswagen", "audi": "audi", "seat": "seat", "skoda": "skoda", "bmw": "bmw",
            "mercedes": "mercedes-benz", "merco": "mercedes-benz", "opel": "opel", "alfa": "alfa romeo", "romeo": "alfa romeo",
            "fiat": "fiat", "lancia": "lancia", "peugeot": "peugeot", "citroen": "citroen", "renault": "renault",
            "dacia": "dacia", "ford": "ford", "volvo": "volvo", "toyota": "toyota", "nissan": "nissan", "mazda": "mazda",
            "honda": "honda", "hyundai": "hyundai", "kia": "kia", "mini": "mini", "saab": "saab", "suzuki": "suzuki",
            "jeep": "jeep", "porsche": "porsche", "subaru": "subaru", "mitsubishi": "mitsubishi"}
# modèle dit par l'utilisateur → (marque, début du modèle dans la base)
_MODELES = {}
for _m, _l in {
    "volkswagen": "golf polo passat touran tiguan caddy jetta sharan transporter scirocco touareg amarok arteon",
    "audi": "a1 a3 a4 a5 a6 a7 a8 q2 q3 q5 q7 tt s3 rs3", "seat": "ibiza leon altea toledo alhambra exeo ateca",
    "skoda": "octavia fabia superb yeti roomster kodiaq",
    "opel": "astra corsa vectra zafira insignia meriva signum mokka", "renault": "clio megane laguna scenic kangoo trafic master espace twingo captur",
    "peugeot": "206 207 208 307 308 407 508 607 807 3008 5008 partner expert", "citroen": "c2 c3 c4 c5 c6 c8 berlingo jumpy xsara",
    "ford": "focus fiesta mondeo kuga transit galaxy", "fiat": "punto stilo bravo doblo ducato panda croma multipla tipo",
    "alfa romeo": "147 156 159 166 gt gtv mito giulietta brera spider giulia stelvio", "lancia": "delta musa ypsilon thesis lybra",
    "volvo": "v50 s40 c30 v70 xc60 xc90 v40 s60", "toyota": "avensis auris yaris corolla rav4 hilux",
    "nissan": "qashqai juke navara", "dacia": "duster sandero logan"}.items():
    for _x in _l.split():
        _MODELES[_x] = (_m, _x)
# châssis → (marque, modèle de la base, première année, dernière année)
_CHASSIS = {"e46": ("bmw", "3 series", 1998, 2006), "e90": ("bmw", "3 series", 2005, 2012), "e91": ("bmw", "3 series", 2005, 2012),
            "e92": ("bmw", "3 series", 2006, 2013), "f30": ("bmw", "3 series", 2012, 2018), "f31": ("bmw", "3 series", 2012, 2019),
            "g20": ("bmw", "3 series", 2018, 2026), "e60": ("bmw", "5 series", 2003, 2010), "e61": ("bmw", "5 series", 2004, 2010),
            "e39": ("bmw", "5 series", 1995, 2003), "f10": ("bmw", "5 series", 2010, 2016), "f11": ("bmw", "5 series", 2010, 2016),
            "e87": ("bmw", "1 series", 2004, 2011), "e81": ("bmw", "1 series", 2007, 2011), "f20": ("bmw", "1 series", 2011, 2019),
            "e53": ("bmw", "x5", 1999, 2006), "e70": ("bmw", "x5", 2007, 2013), "f15": ("bmw", "x5", 2013, 2018),
            "e83": ("bmw", "x3", 2003, 2010), "f25": ("bmw", "x3", 2010, 2017), "e84": ("bmw", "x1", 2009, 2015),
            "w203": ("mercedes-benz", "c-klasse", 2000, 2007), "s203": ("mercedes-benz", "c-klasse", 2000, 2007),
            "w204": ("mercedes-benz", "c-klasse", 2007, 2014), "s204": ("mercedes-benz", "c-klasse", 2007, 2014),
            "w205": ("mercedes-benz", "c-klasse", 2014, 2021), "w210": ("mercedes-benz", "e-klasse", 1995, 2002),
            "w211": ("mercedes-benz", "e-klasse", 2002, 2009), "w212": ("mercedes-benz", "e-klasse", 2009, 2016),
            "w168": ("mercedes-benz", "a-klasse", 1997, 2004), "w169": ("mercedes-benz", "a-klasse", 2004, 2012),
            "w176": ("mercedes-benz", "a-klasse", 2012, 2018), "w163": ("mercedes-benz", "m-klasse", 1997, 2005),
            "w164": ("mercedes-benz", "m-klasse", 2005, 2011)}
# génération dite en chiffre ou en code : (modèle, génération) → années de lancement
_GENERATIONS = {("golf", "4"): (1997, 2003), ("golf", "5"): (2003, 2008), ("golf", "6"): (2008, 2012), ("golf", "7"): (2012, 2019),
                ("golf", "8"): (2019, 2026), ("polo", "4"): (2001, 2009), ("polo", "5"): (2009, 2017), ("polo", "6"): (2017, 2026),
                ("a3", "8l"): (1996, 2003), ("a3", "8p"): (2003, 2012), ("a3", "8v"): (2012, 2020), ("a4", "b5"): (1994, 2001),
                ("a4", "b6"): (2000, 2004), ("a4", "b7"): (2004, 2008), ("a4", "b8"): (2007, 2015), ("a4", "b9"): (2015, 2024),
                ("passat", "b5"): (1996, 2005), ("passat", "b6"): (2005, 2010), ("passat", "b7"): (2010, 2014), ("passat", "b8"): (2014, 2023),
                ("megane", "2"): (2002, 2008), ("megane", "3"): (2008, 2016), ("megane", "4"): (2016, 2023), ("clio", "2"): (1998, 2005),
                ("clio", "3"): (2005, 2012), ("clio", "4"): (2012, 2019), ("astra", "g"): (1998, 2004), ("astra", "h"): (2004, 2009),
                ("astra", "j"): (2009, 2015), ("astra", "k"): (2015, 2021), ("corsa", "c"): (2000, 2006), ("corsa", "d"): (2006, 2014),
                ("vectra", "c"): (2002, 2008), ("zafira", "b"): (2005, 2011), ("zafira", "c"): (2011, 2019), ("delta", "3"): (2008, 2014),
                ("focus", "2"): (2004, 2011), ("focus", "3"): (2011, 2018), ("octavia", "2"): (2004, 2013), ("octavia", "3"): (2013, 2020),
                ("leon", "2"): (2005, 2012), ("leon", "3"): (2012, 2020), ("ibiza", "4"): (2008, 2017), ("a6", "c5"): (1997, 2004),
                ("a6", "c6"): (2004, 2011), ("a6", "c7"): (2011, 2018)}
_ENERGIE = {"tdi": "diesel", "hdi": "diesel", "jtd": "diesel", "jtdm": "diesel", "multijet": "diesel", "mjet": "diesel", "cdti": "diesel",
            "dci": "diesel", "tdci": "diesel", "cdi": "diesel", "d4d": "diesel", "crdi": "diesel", "dti": "diesel", "bluehdi": "diesel",
            "tfsi": "gasoline", "tsi": "gasoline", "fsi": "gasoline", "thp": "gasoline", "tce": "gasoline", "vti": "gasoline", "tbi": "gasoline",
            "puretech": "gasoline", "ecoboost": "gasoline", "jts": "gasoline", "tjet": "gasoline"}
_SIGLE = {"jtd": r"jtd", "jtdm": r"jtd|multijet", "multijet": r"multijet|jtd", "mjet": r"multijet|jtd", "hdi": r"hdi", "tdi": r"tdi", "cdti": r"cdti",
          "dci": r"dci", "tdci": r"tdci|duratorq", "cdi": r"cdi", "tfsi": r"tfsi", "tsi": r"tsi", "d4d": r"d-?4d"}


def _mot_vehicule(m):
    return m in _MARQUES or m in _MODELES or m in _CHASSIS or m in _ENERGIE or bool(re.fullmatch(r"\d{2,3}[dit]|[cesa]\d{3}", m))


def mots_vehicule(question):
    """Mots de la question qui ne font que nommer le véhicule (« golf 6 1.6 tdi 105 »)."""
    v = analyser_vehicule(question)
    m = {p for x in v["_vus"] for p in [x, x.rstrip("s")] + x.split(".")}
    return {qr._SYN.get(x, x) for x in m} | {x for x in qr._mots(question) if _mot_vehicule(x)}


def analyser_vehicule(question):
    """Ce que la question dit du véhicule : marque, modèle, années, cylindrée, énergie, puissance + mots utilisés."""
    t = " " + qr._sans_accent(question).replace("’", "'") + " "
    t = re.sub(r"(\d)\s*[,]\s*(\d)\s*(?=l\b|\s)", r"\1.\2 ", t)
    v, vus = {}, set()
    mots = re.findall(r"[a-z0-9.]+", t)
    for m in mots:
        if m in _MARQUES:
            v["marque"] = _MARQUES[m]
            vus.add(m)
    for i, m in enumerate(mots):
        if m in _CHASSIS:
            v["marque"], v["modele"], v["de"], v["a"] = _CHASSIS[m]
            v["chassis"] = m
            vus.add(m)
        elif m in _MODELES and "modele" not in v and v.get("marque", _MODELES[m][0]) == _MODELES[m][0]:
            if m.isdigit() and i + 1 < len(mots) and mots[i + 1] in ("ch", "cv", "nm", "hp"):
                continue
            v["marque"], v["modele"] = _MODELES[m]
            vus.add(m)
            if i + 1 < len(mots) and re.fullmatch(r"[1-8]|i{1,3}|iv|vi{0,3}", mots[i + 1]):
                vus.add(mots[i + 1])                     # génération absente de la table : les années affichées départagent
            for s in mots[i + 1:i + 4]:                  # « golf 6 », « a4 b8 », « golf vi »
                s2 = {"iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "iii": "3", "ii": "2"}.get(s, s)
                if (m, s2) in _GENERATIONS:
                    v["de"], v["a"] = _GENERATIONS[(m, s2)]
                    v["gen"] = s2
                    vus.add(s)
                    break
    m = re.search(r"(?<![\d.])([0-6])\.(\d)(?![\d.])", t)
    if m:
        v["cyl"] = int(m[1]) * 1000 + int(m[2]) * 100
        vus.add(m[0])
    for m in mots:
        if m in _ENERGIE:
            v["energie"], v["sigle"] = _ENERGIE[m], m
            vus.add(m)
    if "energie" not in v:
        v.update({"energie": "diesel"} if re.search(r"\bdiesel\b", t) else {"energie": "gasoline"} if re.search(r"\bessence\b", t) else {})
    # « 320d », « 335i », « c220 », « 220 cdi »
    m = re.search(r"\b([1-8]\d\d)\s?(d|i|td|ci|cd)\b", t)
    if m and v.get("marque", "bmw") == "bmw" and "modele" not in v or (m and v.get("marque") == "bmw"):
        v["marque"] = "bmw"
        v.setdefault("modele", {"m": "m"}.get("", f"{m[1][0]} series"))
        v["badge"] = m[1] + m[2]
        v["energie"] = "diesel" if "d" in m[2] else "gasoline"
        vus |= {m[0].strip(), m[1], m[1] + m[2]}
    m = re.search(r"\b([aceg])\s?-?(?:klasse|classe)?\s?(\d{3})\b", t)
    if m and v.get("marque") == "mercedes-benz":
        v.setdefault("modele", f"{m[1]}-klasse")
        v["badge"] = m[2]
        vus |= {m[1] + m[2], m[2], m[1]}
    elif v.get("marque") == "mercedes-benz":
        m = re.search(r"\b(\d{3})\s?cdi\b", t)
        if m:
            v["badge"] = m[1]
            vus |= {m[1], m[1] + "cdi"}
    m = re.search(r"\b(\d{2,3})\s?(?:ch|cv|chevaux|hp)\b", t)
    if m:
        v["ch"] = int(m[1])
        vus |= {m[1], m[1] + "ch", m[1] + "cv"}
    else:
        for n in re.findall(r"(?<![\w.])(\d{2,3})(?![\w.])", t):
            if n not in vus and 60 <= int(n) <= 650 and (v.get("cyl") or v.get("badge")) and n != v.get("modele"):
                v["ch"] = int(n)
                vus.add(n)
                break
    m = re.search(r"\b(19[89]\d|20[0-2]\d)\b", t)
    if m:
        v["annee"] = int(m[1])
        vus.add(m[1])
    v["_vus"] = vus
    return v


def _versions():
    if "vers" not in _C:
        from . import base_vehicules
        l = []
        for r in base_vehicules._charger():
            r = dict(r)
            r["_ma"] = qr._sans_accent(r["make"])
            r["_mo"] = qr._sans_accent(r["model"]).replace("mercedes benz ", "").replace("c-class", "c-klasse").replace("e-class", "e-klasse").replace("a-class", "a-klasse")
            l.append(r)
        _C["vers"] = l
    return _C["vers"]


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def moteurs(v):
    """Versions de la base ouverte qui collent à tout ce que la question précise."""
    sans_modele = not v.get("modele")
    if sans_modele and not (v.get("cyl") and v.get("sigle") in _SIGLE):
        return []
    out = []
    for r in _versions():
        if v.get("marque") and r["_ma"] != v["marque"]:
            continue
        if not sans_modele and not re.match(re.escape(v["modele"]) + r"(?![a-z0-9])", r["_mo"]):
            continue
        lab = qr._sans_accent(r["engine_label"])
        if v.get("energie") and v["energie"] not in (r["fuel_type"] or "").lower():
            continue
        cc, ch, a0, a1 = _num(r["displacement_cc"]), _num(r["power_hp"]), _num(r["gen_year_start"]), _num(r["gen_year_end"])
        if v.get("cyl"):                       # « 1.9 » du libellé d'abord ; sinon cylindrée réelle (1248 cm³ = « 1.3 »)
            m = re.search(r"(?<![\d.])(\d\.\d)(?!\d)", lab)
            if (int(float(m[1]) * 1000 + 0.5) != v["cyl"] or (cc and abs(cc - v["cyl"]) > 90)) if m else (not cc or abs(cc - v["cyl"]) > 65):
                continue
        if not ch or ch < 30 or (_num(r["torque_nm"]) or 0) > min(1500, 6 * ch):      # fautes de saisie de la base
            continue
        if v.get("ch") and (not ch or abs(ch - v["ch"]) > 3):
            continue
        if v.get("sigle") in _SIGLE and not re.search(_SIGLE[v["sigle"]], lab):
            continue
        if v.get("badge") and not re.search(r"(?<!\d)" + re.sub(r"(\d)([a-z])", r"\1 ?\2", v["badge"]) + r"(?![a-z0-9])", lab):
            continue
        if v.get("de") and a0 and not (v["de"] - 1 <= a0 < max(v["a"], v["de"] + 1)):
            continue
        if v.get("annee") and a0 and not (a0 <= v["annee"] <= (a1 or 2030)):
            continue
        out.append(r)
    return out


_VEUT_FICHE = re.compile(r"puissance|couple|chevaux|\bch\b|\bcv\b|\bnm\b|fiche technique|caracteristique|cylindree")
_AUTOUR_FICHE = set("puissance couple origine serie cheval moteur fiche technique caracteristique diesel essence version cylindree sortie usine "
                    "maxi max total gti gtd rs quattro donne delivre developpe litre l a d quelle classe klasse serie voiture auto".split())


def _reste(question, v, autour):
    vus = {qr._SYN.get(x, x) for x in v["_vus"]} | v["_vus"]
    vus |= {p for x in v["_vus"] for p in x.split(".")} | {x.rstrip("s") for x in v["_vus"]}
    if v.get("cyl"):
        vus |= {f"{v['cyl'] // 100 % 10}{x}" for x in ("d", "i", "l", "t", "tdi", "hdi", "dci")}
    return [m for m in qr._mots(question) if m not in vus and m not in autour and not _mot_vehicule(m)]


def _tableau(ms, maxi=8):
    """Versions regroupées : « 143 ch / 320 Nm (2008-2012) »."""
    g = OrderedDict()
    for r in sorted(ms, key=lambda r: (_num(r["power_hp"]) or 0, r["gen_year_start"])):
        if _num(r["power_hp"]) and _num(r["torque_nm"]):
            g.setdefault((int(_num(r["power_hp"])), int(_num(r["displacement_cc"]) or 0)), []).append(r)
    l = []
    for (ch, cc), rs in g.items():
        nm = Counter(int(_num(r["torque_nm"])) for r in rs)
        bons = sorted(n for n, _ in nm.most_common(3))
        ans = [int(_num(r["gen_year_start"])) for r in rs if _num(r["gen_year_start"])]
        fin = [int(_num(r["gen_year_end"])) for r in rs if _num(r["gen_year_end"])]
        l.append(f"- {ch} ch / {' ou '.join(map(str, bons))} Nm" + (f", {cc} cm³" if cc else "")
                 + (f" ({min(ans)}–{max(fin) if fin else '…'})" if ans else ""))
    return l[:maxi], len(l)


def _nom_vehicule(v):
    n = v.get("marque", "").title().replace("Bmw", "BMW").replace("-Benz", "")
    mo = v.get("modele", "")
    n += " " + (mo.upper() if len(mo) <= 3 or re.search(r"\d", mo) else mo.capitalize()).replace("SERIES", "Series")
    for k in ("gen", "chassis"):
        if v.get(k):
            n += " " + v[k].upper()
    if v.get("badge"):
        n += " " + v["badge"]
    if v.get("cyl"):
        n += f" {v['cyl'] / 1000:.1f}"
    if v.get("sigle"):
        n += " " + v["sigle"].upper().replace("DCI", "dCi").replace("HDI", "HDi")
    return re.sub(r"\s+", " ", n).strip()


def fiche(question):
    t = qr._sans_accent(question)
    if not _VEUT_FICHE.search(t) or re.search(r"embrayage|boite|limite|serrage|stage|turbo|reprog|apres|encaisse|tient|supporte|combien.*(gagn|prend)", t):
        return None
    v = analyser_vehicule(question)
    if not (v.get("cyl") or v.get("badge") or v.get("sigle")) or _reste(question, v, _AUTOUR_FICHE):
        return None
    ms = moteurs(v)
    l, n = _tableau(ms)
    if not l:
        return None
    r = f"{_nom_vehicule(v)}, valeurs d'origine :\n" + "\n".join(l)
    if n > len(l):
        r += f"\n(et {n - len(l)} autres versions)"
    if n > 1:
        r += "\nPlusieurs versions existent : donne-moi l'année ou la puissance de la carte grise pour savoir laquelle est la tienne."
    return _rep(r, PROBABLE, ["base ouverte de 31 000 moteurs (à recouper avec la carte grise)"])


# ---------------------------------------------------------------------------------------------- calculateur d'un véhicule
_VEUT_ECU = re.compile(r"calculateur|\becu\b|boitier moteur|\bdde\b|\bdme\b")
_AUTOUR_ECU = set("ecu calculateur monte equipe trouve marque type moteur diesel essence modele boitier dedans a on y dde dme origine auto voiture classe "
                  "klasse serie reference litre l bosch siemens delphi gti gtd version annee turbo".split())


def table_ecu():
    return _json("ecu", TABLE_ECU).get("entrees", [])


def _entrees_ecu(question):
    t = " " + re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.+]+", " ", qr._sans_accent(question).replace(",", "."))) + " "
    v = analyser_vehicule(question)
    out = []
    for e in table_ecu():
        if e.get("marques") and v.get("marque") and v["marque"] not in e["marques"]:
            continue
        if not all(re.search(m, t) for m in e["motifs"]):
            continue
        if e.get("sauf") and re.search(e["sauf"], t):
            continue
        if e.get("annees") and v.get("annee") and not e["annees"][0] <= v["annee"] <= e["annees"][1]:
            continue
        if e.get("ch") and v.get("ch") and not e["ch"][0] <= v["ch"] <= e["ch"][1]:
            continue
        out.append(e)
    haut = max((e.get("rang", 1) for e in out), default=0)        # la ligne la plus précise l'emporte
    return [e for e in out if e.get("rang", 1) == haut], v


def _texte_ecu(es):
    l = []
    for e in es:
        a = f" ({e['annees'][0]}–{e['annees'][1] if e['annees'][1] < 2027 else '…'})" if e.get("annees") else ""
        l.append(f"{e['nom']}{a} : **{e['ecu']}**" + (f". {e['note']}" if e.get("note") else ""))
    return l


def calculateur(question):
    if not _VEUT_ECU.search(qr._sans_accent(question)):
        return None
    es, v = _entrees_ecu(question)
    if _reste(question, v, _AUTOUR_ECU):
        return None
    if not es:                              # véhicule compris mais absent de la table : on le dit, l'IA ne devine pas
        if not v.get("marque"):
            return None
        return _rep(f"Je n'ai pas le calculateur de ce véhicule ({_nom_vehicule(v)}) dans ma table, donc je ne le devine pas. Pour le savoir : "
                    "l'étiquette du boîtier, l'identification à la valise, ou glisse le fichier lu dans MapGab, il reconnaît la famille. "
                    "Précise aussi le moteur, la puissance et l'année si tu ne l'as pas fait.", INCONNU, [])
    l = _texte_ecu(es)
    r = l[0] if len(l) == 1 else "Selon l'année et la version :\n" + "\n".join("- " + x for x in l)
    r += "\nPour en être sûr : l'étiquette du boîtier, ou l'identification lue par MapGab dans le fichier, font foi."
    return _rep(r, SURE if all(e.get("niveau") == SURE for e in es) else PROBABLE,
                dict.fromkeys(s for e in es for s in e.get("sources", [])))


def numero_bosch(question):
    n = re.findall(r"\b(0\s?2[68]1\s?\d{3}\s?\d{3})\b", question)
    if not n:
        return None
    base = _json("num", NUMEROS).get("numeros_bosch") or {}
    k = re.sub(r"\s", "", n[0])
    x = base.get(k)
    typ = "diesel" if k.startswith("0281") else "essence"
    if not x:
        return _rep(f"{k} : référence d'un calculateur Bosch {typ}. Elle n'est pas dans ma base, je ne peux pas dire sur quelle voiture sans le fichier.",
                    PROBABLE, ["numérotation Bosch"]) if len(qr._mots(question)) <= 5 else None
    d = [x.get("carMake"), x.get("carType"), x.get("engineType")]
    r = f"{k} : calculateur Bosch **{x.get('ecuType') or '?'}** ({typ}), " + " ".join(str(i) for i in d if i)
    if x.get("hp"):
        r += f", {x['hp']} ch" + (f" / {x['tq']} Nm" if x.get("tq") else "") + " d'origine"
    return _rep(r + ".", PROBABLE, ["base de 3 167 numéros Bosch (VAGEDCSuite)"])


# ---------------------------------------------------------------------------------------------- bibliothèque de l'utilisateur
_BIBLIO = re.compile(r"fichiers?\b.*\bj ?'? ?ai\b|biblioth|mes (fichiers?|cartos?)|\btu as\b|as[- ]tu|dans ma base|catalogue|sur mes disques")


def bibliotheque(question):
    t = qr._sans_accent(question)
    if not _BIBLIO.search(t) or not re.search(r"fichier|carto|\bori\b|origine|biblioth|catalogue", t):
        return None
    if re.search(r"comment|pourquoi|ajout|supprim|expliqu", t):
        return None
    vides = set("fichier fichiers cartos carto ai bibliotheque base catalogue disque as tu liste lister montre cherche trouve nombre existe avoir ori origine original "
                "modifie stage voiture ecu calculateur type marque total".split())
    mots = [m for m in re.findall(r"[a-z0-9.\-]+", re.sub(r"\b(tu )?as[- ]tu\b|\bai[- ]je\b|\ba[- ]t[- ]on\b", " ", t)) if m.strip("-.") and m not in qr._VIDES_N and m not in vides and qr._SYN.get(m, m) not in vides
            and m.rstrip("s") not in vides and len(m) > 1]
    v = analyser_vehicule(question)
    try:                                    # comptes exacts, faits par la base (la recherche de l'onglet est limitée à 200 lignes)
        from . import catalogue
        db = catalogue.biblio._db()
        catalogue._table(db)
        total = db.execute("SELECT COUNT(*) FROM catalogue").fetchone()[0]
        ou, par = [], []
        for m in mots[:4]:
            if v.get("modele") == m and v["marque"] not in ("bmw", "mercedes-benz"):
                ou.append("modele = ?")           # « gt » : le modèle GT, pas GTV ni un nom de fichier qui contient « gt »
                par.append(m.upper())
            else:
                ou.append("(marque||' '||modele||' '||moteur||' '||calculateur||' '||logiciel||' '||materiel||' '||nom) LIKE ?")
                par.append(f"%{m}%")
        w = " AND ".join(ou) or "1"
        arbre = [dict(zip(("marque", "modele", "calculateur", "fichiers"), x)) for x in db.execute(
            f"SELECT marque, modele, calculateur, COUNT(*) FROM catalogue WHERE {w} GROUP BY 1, 2, 3 ORDER BY 4 DESC LIMIT 8", par)]
        nb, ori = db.execute(f"SELECT COUNT(*), COALESCE(SUM(role='origine'), 0) FROM catalogue WHERE {w}", par).fetchone()
        lignes = [dict(zip(("nom", "logiciel"), x)) for x in db.execute(
            f"SELECT MIN(nom), logiciel FROM catalogue WHERE {w} AND role='origine' GROUP BY logiciel LIMIT 3", par)]
    except Exception:  # noqa
        return None
    if not total:
        return _rep("Ta bibliothèque est vide pour l'instant : ajoute un disque ou un dossier dans l'onglet Bibliothèque.", SURE, ["ton catalogue"])
    if not mots:
        c = db.execute("SELECT marque, COUNT(*) FROM catalogue GROUP BY marque ORDER BY 2 DESC LIMIT 6").fetchall()
        return _rep(f"Ta bibliothèque contient {_n(total)} fichiers classés. Les plus nombreux : "
                    + ", ".join(f"{k if k != '?' else 'marque inconnue'} ({_n(n)})" for k, n in c) + ".", SURE, ["ton catalogue"])
    nom = " ".join(mots[:4]).upper()
    if not nb:
        return _rep(f"Aucun fichier de ta bibliothèque ne correspond à « {nom} » (sur {_n(total)} fichiers). Beaucoup de fichiers "
                    "n'ont pas de modèle dans leur nom : essaie avec le calculateur ou le numéro de logiciel.", SURE, ["ton catalogue"])
    r = f"{_n(nb)} fichier{'s' if nb > 1 else ''} pour « {nom} », dont {_n(ori)} d'origine :\n" + "\n".join(
        f"- {a['marque'] if a['marque'] != '?' else 'Marque inconnue'} {a['modele'] if a['modele'] != '?' else '(modèle inconnu)'} · {a['calculateur']} : {a['fichiers']}".replace("  ", " ") for a in arbre)
    ex = lignes
    if ex:
        r += "\nExemples d'origines : " + " ; ".join(f"{x['nom']} (logiciel {x['logiciel'] or '?'})" for x in ex)
    return _rep(r, SURE, ["ton catalogue"])


# ---------------------------------------------------------------------------------------------- estimation d'un stage 1
def gain(question):
    t = qr._sans_accent(question)
    if not re.search(r"\bstage ?1\b(?!\+)", t) or not re.search(r"combien|gain|puissance|chevaux|couple", t) or re.search(r"stage ?2|consigne|limiteur|rampe|rail|monter|boite", t):
        return None
    v = analyser_vehicule(question)
    if not (v.get("cyl") or v.get("badge")) or [m for m in _reste(question, v, _AUTOUR_FICHE) if m not in ("stage", "1", "gain", "gagner", "gagne", "avec", "apre", "attendre",
                                                                                           "obtenir", "reprog", "espere", "esperer", "prendre", "prend", "typique")]:
        return None
    ms = moteurs(v)
    turbo = v.get("energie") == "diesel" or v.get("sigle") in ("tfsi", "tsi", "thp", "tce", "tbi", "tjet", "ecoboost")
    l = Counter((int(_num(r["power_hp"])), int(_num(r["torque_nm"]))) for r in ms if _num(r["torque_nm"]))
    chs = {c for c, _ in l}
    if not l or not turbo or max(chs) - min(chs) > 4:          # plusieurs puissances : il faut d'abord savoir laquelle
        return None
    ch, nm = l.most_common(1)[0][0]
    a, b, c, d = (1.15, 1.30, 1.15, 1.25) if v.get("energie") == "diesel" else (1.15, 1.35, 1.15, 1.35)
    return _rep(f"{_nom_vehicule(v)} : {ch} ch / {nm} Nm d'origine. Un stage 1 sérieux donne en général entre {_n(ch * a)} et {_n(ch * b)} ch, "
                f"et entre {_n(nm * c)} et {_n(nm * d)} Nm.\nC'est une fourchette typique, pas une mesure : la boîte, l'embrayage et l'état du turbo "
                "fixent la vraie limite. Seuls un log et un banc confirment.", PROBABLE, ["base ouverte de moteurs", "gains typiques stage 1"])


# ---------------------------------------------------------------------------------------------- référence inconnue
_REFERENCE = re.compile(r"(?<![\w.])(?=[a-z0-9\-]*\d)(?=[a-z0-9\-]*[a-z])[a-z0-9][a-z0-9\-]{2,14}(?![\w.])")
_VALEUR = re.compile(r"combien|limite|maxi?\b|maximum|tient|supporte|encaisse|debit|puissance|couple|pression|resistance|quantite|capacite|reference|adresse|prix|cote|jeu\b")


# données chiffrées propres à un modèle : jamais laissées à l'IA si la base ne les a pas
_DONNEE = re.compile(r"\bhuile\b(?!.*(fume|consomm|bleu|fuit|turbo))|pression (de |des )?pneus?|\bfusible|\brelais\b.*\bou\b|jeu (aux |des )?soupapes|"
                     r"quantite de liquide|liquide de (refroidissement|frein)\b.*(quel|norme)|numero (de |d')?(piece|serie)|cote de|ecartement|\bamperage")


def _web(question, exige, delai=9):
    """Extraits Internet montrés tels quels (jamais réécrits par l'IA), avec leur site."""
    try:
        from concurrent.futures import ThreadPoolExecutor
        from urllib.parse import urlparse
        from . import web
        ex = ThreadPoolExecutor(1)
        try:
            res = ex.submit(web.rechercher, question[:120], 6).result(timeout=delai)
        finally:
            ex.shutdown(wait=False)
        if not isinstance(res, list):
            return ""
        plat = lambda x: re.sub(r"[\s\-]", "", qr._sans_accent(x.get("titre", "") + x.get("extrait", "")))
        bons = [x for x in res if x.get("extrait") and all(k in plat(x) for k in exige)]
        if bons:
            return "\n\nCe que des sites en disent (non vérifié, à recouper) :\n" + "\n".join(
                f"- {urlparse(x.get('url', '')).netloc} : {x['extrait'][:220]}" for x in bons[:3])
    except Exception:  # noqa — pas d'Internet
        pass
    return ""


def _vocabulaire():
    if "voc" not in _C:
        t = " ".join(f.read_text(encoding="utf-8") for f in (RACINE / "connaissances").rglob("*") if f.suffix in (".md", ".json"))
        _C["voc"] = set(re.findall(r"[a-z0-9]+", qr._sans_accent(t)))
    return _C["voc"]


def inconnu(question):
    """Une valeur est demandée pour une référence dont la base ne dit rien (« GT1749V », « 0A5 ») : le dire, sans laisser
    l'IA fabriquer un chiffre. Extraits Internet joints tels quels quand il y en a."""
    t = qr._sans_accent(question)
    if re.search(r"\badresses?\b|\boffset\b", t) and re.search(r"carte|consigne|limiteur|turbo|couple|rail|1037\d{6}", t):
        return _rep("L'adresse d'une carte change à chaque version de logiciel : je ne la donne jamais sans le fichier. Ouvre ta carto dans "
                    "MapGab : onglet Cartes, elle est listée avec son adresse et son niveau de certitude. Si elle manque, l'onglet "
                    "Identification la retrouve avec un log guidé.", SURE, ["règle MapGab"])
    if not _VALEUR.search(t) and not _DONNEE.search(t):
        return None
    if _DONNEE.search(t) and not qr.proche(question):
        m = _DONNEE.search(t)
        return _rep(f"Je n'ai pas cette donnée précise ({m[0].strip()}) dans ma base, et une valeur inventée pourrait faire des dégâts. "
                    "Où la trouver : carnet d'entretien ou notice, étiquette (portière, trappe à carburant, boîte à fusibles), revue "
                    "technique, ou concession avec le numéro de châssis." + _web(question, []), INCONNU, [])
    refs = [r for r in _REFERENCE.findall(t) if not _mot_vehicule(r) and r not in analyser_vehicule(question)["_vus"]
            and not re.fullmatch(r"\d+(nm|ch|cv|kw|bar|mbar|mg|km|l|v|t|d|i|e|eme|er|h|s|m)|stage\d|\d+v|e85|sp9[58]|euro\d", r) and not qr.CODE.fullmatch(r)]
    refs = [r for r in refs if r.replace("-", "") not in _vocabulaire()]
    if not refs:
        return None
    ref = refs[0].upper()
    r = (f"Je n'ai pas de donnée fiable sur « {ref} », donc je ne donne pas de chiffre. Pour l'avoir : la fiche du fabricant de la pièce "
         "ou la revue technique, avec cette référence exacte.")
    r += _web(question, [ref.lower().replace("-", "")])
    return _rep(r, INCONNU, [])


# ---------------------------------------------------------------------------------------------- ce que MapGab ne fait pas
def refus(question):
    t = qr._sans_accent(question)
    if not re.search(r"\b(desactiv\w*|supprim\w*|enlev\w*|vir(er|e)|delet\w*|off|condamn\w*|bouch(er|e)|retir\w*|sans)\b.{0,40}\b(fap|dpf|egr|adblue|scr|catalyseur|cata|nox)\b"
                     r"|\b(fap|dpf|egr|adblue|scr|cata\w*)\b.{0,12}\b(off|delete|desactive\w*)\b", t) or re.search(r"\bdefaut|\bcodes?\b|voyant|demonter|nettoy", t):
        return None
    return _rep("MapGab ne supprime ni ne désactive le FAP, l'EGR, l'AdBlue/SCR ou le catalyseur : c'est interdit sur un véhicule et ça se paie "
                "au contrôle technique. Je peux t'aider à réparer la cause : tests de la vanne EGR, capteur de pression différentielle, "
                "injecteur qui fuit, régénération qui n'aboutit pas, FAP à nettoyer ou à remplacer. Donne-moi les codes défaut et le moteur.",
                SURE, ["règle MapGab"])


# ---------------------------------------------------------------------------------------------- entrée
def repondre(question):
    """Réponse sûre et immédiate, ou None (l'IA prend le relais, avec contexte())."""
    if len(question) > 220:
        return None
    if qr.reponse_directe(question) is None:
        try:
            r = inconnu(question)
        except Exception:  # noqa
            r = None
        if r:
            return {**r, "par": "inconnu"}
    for f in (refus, codes, calcul, numero_bosch, bibliotheque, calculateur, fiche, gain):
        try:
            r = f(question)
        except Exception:  # noqa — une base abîmée ne doit jamais bloquer l'assistant
            r = None
        if r:
            r["par"] = f.__name__
            return r
    return None


def contexte(question):
    """Données des bases utiles à la question, à joindre à l'IA quand la réponse n'est pas directe."""
    l = []
    try:
        for c in list(dict.fromkeys(x.upper() for x in qr.CODE.findall(question)))[:3]:
            f = _fiche_code(c)
            l.append(f[0] if f else _code_inconnu(c))
        c = calcul(question, force=True)
        if c:
            l.append("Calcul fait par MapGab (juste) : " + c["r"].replace("**", ""))
        t = qr._sans_accent(question)
        es, v = _entrees_ecu(question)
        if es and (v.get("marque") or v.get("cyl")) and len(es) <= 4:
            l.append("Calculateur : " + " / ".join(x.replace("**", "") for x in _texte_ecu(es)))
        if v.get("modele") and (v.get("cyl") or v.get("badge") or v.get("sigle")):
            tb, _n2 = _tableau(moteurs(v), 4)
            if tb:
                l.append(f"{_nom_vehicule(v)}, valeurs d'origine (à recouper) :\n" + "\n".join(tb))
        if re.search(r"\b0\s?2[68]1", t):
            n = numero_bosch(question)
            if n:
                l.append(n["r"])
    except Exception:  # noqa
        pass
    return ("\nDonnées des bases de MapGab (utilise-les telles quelles) :\n" + "\n".join(l)) if l else ""
