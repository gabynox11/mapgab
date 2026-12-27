"""Noms venus de la bibliothèque (WinOLS, ECM Titanium, noms constructeur d'un autre logiciel) : des pistes, pas des preuves.

Chaque piste est mise en français, puis confrontée au contenu de la carte (axes, valeurs, sens de variation) :
  * vérifiée  : le contenu a bien l'allure physique annoncée → « probable » ;
  * neutre    : la carte ne fait rien (sortie = entrée, ou même valeur partout) → dit tel quel ;
  * corrigée  : le contenu montre clairement autre chose → nom d'après le contenu, « probable » ;
  * écartée   : le contenu contredit le nom et ne dit pas ce que c'est → plus de nom, et plus de rôle pour un stage ;
  * ouverte   : rien ne permet de trancher → « piste ».
Aucune adresse ici : la traduction suit la façon publique dont Bosch construit ses noms (organe_grandeurDétail_TYPE)."""
import re

import numpy as np

VERIFIEE, NEUTRE, CORRIGEE, ECARTEE, OUVERTE = "vérifiée", "neutre", "corrigée", "écartée", "ouverte"
AXE = "axe"                    # seul l'axe concorde : assez pour un nom relevé sur CE logiciel, pas pour un nom d'un autre
SYMBOLE = re.compile(r"^([A-Z][A-Za-z0-9]+)_([a-z]+|Nu)([A-Z0-9]\w*?)?_(MAP|CUR|GMAP|GCUR)$")
SOURCES = re.compile(r"^(winols|ecm|A2L|DAMOS|XDF|KP|communauté)", re.I)

PRECIS = {                                                # les plus courants, dits simplement
    "Rail_dvolPreCtl": "Rail : débit de pompe prévu", "Rail_dvolLeak": "Rail : débit de fuite haute pression",
    "EGSys_cpEG": "Échappement : chaleur spécifique des gaz", "EGSys_dmAir": "Échappement : débit d'air estimé",
    "EGSys_tIAT": "Échappement : température d'air admis estimée", "EGSys_tManf": "Échappement : température au collecteur estimée",
    "EGSys_wThresLSU": "Sonde lambda : énergie à atteindre avant chauffage", "InjVlv_tWvCor": "Injecteur : température pour la correction d'onde",
    "InjCrv_tiPiI1ETSCorStrt": "Pré-injection au démarrage selon la température d'eau",
    "AirCtl_mDes": "Masse d'air demandée (régulation EGR)", "FMTC_trq2q": "Conversion couple → gazole",
}
ORGANES = {"Rail": "Rail", "RailCD": "Rail", "PCR": "Turbo", "PCV": "Régulateur de rail", "MeUn": "Doseur de gazole", "MeUnCD": "Doseur de gazole",
           "HPUn": "Pompe haute pression", "InjCrv": "Injection", "InjVlv": "Injecteur", "InjVCD": "Injecteur", "AirCtl": "Air / EGR", "EGSys": "Échappement",
           "EGT": "Échappement", "EGPp": "Échappement", "PFlt": "Filtre à particules", "ASMod": "Modèle d'air", "FMTC": "Couple / gazole",
           "FlMng": "Limite de fumée", "FMA": "Coupure d'injection", "AccPed": "Pédale", "EngPrt": "Protection moteur", "EngM": "Moteur",
           "LSU": "Sonde lambda", "LSUCD": "Sonde lambda", "GlwCtl": "Préchauffage", "Gearbx": "Boîte de vitesses", "CrCtl": "Régulateur de vitesse",
           "CmbChb": "Chambre de combustion", "CoEng": "Moteur", "LIGov": "Ralenti", "ActMod": "Couple", "Alt": "Alternateur"}
GRANDEURS = {"p": "pression", "t": "température", "ti": "durée", "q": "quantité de gazole", "dvol": "débit", "m": "masse", "dm": "débit d'air",
             "fac": "facteur", "r": "pourcentage", "n": "régime", "phi": "angle", "trq": "couple", "cp": "chaleur spécifique", "w": "énergie",
             "pwr": "puissance", "eta": "rendement", "st": "état", "num": "numéro"}
DETAILS = [("PreCtl", "pré-commande"), ("CorStrt", "correction au démarrage"), ("Strt", "au démarrage"), ("Cor", "correction"), ("Max", "maxi"),
           ("Min", "mini"), ("Lim", "limite"), ("Des", "demandé"), ("Bas", "base"), ("Thres", "seuil"), ("Rgn", "pendant la régénération"),
           ("ETS", "selon la température d'eau"), ("CTS", "selon la température d'eau"), ("FTS", "selon la température du gazole"),
           ("IATS", "selon la température d'air"), ("ATS", "selon la température d'air"), ("APS", "selon l'altitude"), ("MI1", "injection principale"),
           ("PiI1", "pré-injection 1"), ("PiI2", "pré-injection 2"), ("PoI1", "post-injection 1"), ("PoI2", "post-injection 2")]


def _temperature(a):
    return len(a) >= 4 and 2200 <= a[0] and a[-1] <= 4500


def _de(f):
    """Ce que la carte montre d'elle-même."""
    ax, ay, v = [float(x) for x in f.c.axe_x], [float(y) for y in f.c.axe_y], f.v
    egal = f.n[1] > 1 and not f.plat and (bool((v == np.asarray(ax)).all()) or bool((v == np.asarray(ay)[:, None]).all()))
    charge = f.n[1] > 1 and f.regime and 3900 <= f.y1 <= 9000
    # ce qui est demandé au maximum forme un plateau en haut de la charge : l'EGR y est fermé
    air = charge and 1500 <= f.mn and 9000 <= f.mx <= 15000 and float((v[-1] == f.mx).mean()) > .7 and float((v == f.mx).mean()) > .08
    return {"ax": ax, "ay": ay, "identite": egal, "charge": charge, "air": air,
            "pourcent": charge and f.mx == 8192 and f.mn >= 0 and not f.plat,
            "temp_x": _temperature(ax), "temp_y": _temperature(ay),
            "monte": f.n[1] > 1 and f.monte >= .8 and float(np.mean(np.diff(v, axis=1) >= 0)) >= .75
            and float(np.ptp(v, axis=0).max()) > 0 and float(np.ptp(v, axis=1).max()) > 0}


def traduire(nom):
    """Nom constructeur → français, ou None si ce n'en est pas un."""
    m = SYMBOLE.match(nom)
    if not m:
        return None
    for k, fr in PRECIS.items():
        if nom.startswith(k):
            return fr
    organe, g, reste = ORGANES.get(m[1]), GRANDEURS.get(m[2]), m[3] or ""
    if not organe or not g:
        return None
    dits = []
    for cle, fr in DETAILS:
        if cle in reste:
            dits.append(fr)
            reste = reste.replace(cle, " ")
    return f"{organe} : {g}" + (", " + ", ".join(dits[:3]) if dits else "")


def _symbole(nom, f, d):
    """(verdict, raison) pour un nom constructeur."""
    m = SYMBOLE.match(nom)
    g, reste = m[2], m[3] or ""
    if re.search(r"(ETS|CTS|FTS|IATS|ATS)", reste) and not (d["temp_x"] or d["temp_y"]):
        return ECARTEE, "aucun axe de température"
    if "APS" in reste and not any(len(a) > 1 and 300 <= a[0] and a[-1] <= 1300 for a in (d["ax"], d["ay"])):
        return ECARTEE, "aucun axe de pression atmosphérique"
    if g == "cp":
        return (VERIFIEE, "valeurs d'une chaleur spécifique de gaz") if 9500 <= f.mn and f.mx <= 16000 else (ECARTEE, "valeurs impossibles")
    if g == "t" and not re.search(r"Dif|Cor|Ofs", reste):
        if not (2200 <= f.mn and f.mx <= 12500):
            return ECARTEE, "valeurs impossibles pour une température"
        return VERIFIEE, f"de {f.mn / 10 - 273:.0f} à {f.mx / 10 - 273:.0f} °C, crédible"
    if g in ("dm", "dvol") and d["monte"] and f.smn >= 0:
        return VERIFIEE, "le débit monte avec les deux axes"
    if d["temp_x"] or d["temp_y"]:
        if re.search(r"(ETS|CTS|FTS|IATS|ATS)", reste):
            return AXE, "axe de température présent"
    return OUVERTE, "le contenu ne permet pas de trancher"


def lire(nom, f):
    """f : traits de la carte (nommage._F). Renvoie (nom en français, verdict, raison)."""
    d, bas, fr = _de(f), nom.lower(), traduire(nom)
    symb, clair = bool(SYMBOLE.match(nom)), fr or re.sub(r" — lecture seule$| #?\d+$", "", nom)
    air = "Masse d'air demandée (régulation EGR)"
    if d["identite"]:
        return f"Table neutre ({clair})", NEUTRE, "la sortie est égale à l'entrée, elle ne change rien"
    if f.plat:
        if "delta pression" in bas or "seuil" in bas:
            return "Seuil de pression du filtre à particules", OUVERTE, "même valeur partout, rien à comparer"
        m = SYMBOLE.match(nom)
        # un facteur constant à 1 ne fait rien ; une limite constante (couple, quantité…) est réglée ainsi, c'est autre chose
        if f.mx in (1000, 8192, 10000, 16384, 32768) and (m[2] in ("fac", "r") if m else f.mx in (8192, 16384, 32768)):
            return "Table neutre (facteur 1 partout)", NEUTRE, "même facteur partout, elle ne change rien"
        if "temps" in bas and f.mx < 50 or "couple" in bas:
            return "", ECARTEE, f"valeur {f.mx:.0f} partout, ce n'est pas ça"
        return clair, OUVERTE, "même valeur partout, rien à comparer"
    if "masse d'air" in bas or "débit d'als" in bas or "rco" in bas or nom.startswith("AirCtl_mDes"):
        if d["air"]:
            return air, VERIFIEE if "rco" not in bas else CORRIGEE, "régime × charge, plafond en pleine charge"
        return (clair, OUVERTE, "le contenu ne permet pas de trancher") if "rco" in bas or d["charge"] else ("", ECARTEE, "axes ou valeurs d'autre chose")
    if "rail" in bas and "consigne" in bas or nom.startswith("Rail_pSetPoint"):
        if f.n[1] > 1 and f.regime and 13000 <= f.mx <= 20000 and f.mn < 8000 and not d["air"]:
            return clair, VERIFIEE, f"jusqu'à {f.mx / 10:.0f} bar"
        if 10000 <= f.mx < 13000 and not d["air"]:
            return clair, OUVERTE, f"maximum {f.mx / 10:.0f} bar, un peu faible pour une consigne de rail"
        return (air, CORRIGEE, f"plafond à {f.mx:.0f} en pleine charge : une masse d'air, pas une pression de rail") if d["air"] else \
            ("", ECARTEE, f"maximum {f.mx / 10:.0f} bar, trop peu pour une consigne de rail")
    if "pression turbo" in bas or nom.startswith("PCR_pDes"):
        if d["pourcent"]:
            return "Commande du turbo (ailettes)", CORRIGEE, "valeurs de 0 à 100 %, pas une pression"
        if f.n[1] > 1 and f.regime and 800 <= f.mn and 1500 <= f.mx <= 3400:
            return clair, VERIFIEE, f"de {f.mn:.0f} à {f.mx:.0f} mbar"
        return "", ECARTEE, "valeurs impossibles pour une pression de turbo"
    if "couple résistant" in bas:
        if f.smx <= 0 and (d["temp_x"] or d["temp_y"]):
            return "Couple de frottement du moteur", VERIFIEE, "couple négatif, régime × température"
        return clair, OUVERTE, "le contenu ne permet pas de trancher"
    if "temps injection" in bas or "temps d'injection" in bas or "durée d'injection" in bas:
        if f.mx <= 50:
            return "", ECARTEE, f"valeurs de {f.mn:.0f} à {f.mx:.0f} : des numéros de mode, pas des durées"
        return clair, OUVERTE, "le contenu ne permet pas de trancher"
    if "démarrage" in bas and not symb and f.n[1] == 1 and d["ax"][-1] <= 1600 and f.v.ravel()[0] == f.mx and f.v.ravel()[-1] == 0:
        return "Passage du démarrage au moteur tournant", VERIFIEE, "de 100 % à 0 vers 1000 tr/min"
    if "limiteur de couple" in bas and not 300 <= f.mx <= 9000:
        return "", ECARTEE, "valeurs impossibles pour un couple"
    if re.search(r"_tLin", nom) and f.n[1] == 1 and 2200 <= f.mn and f.mx <= 12500:
        return "Courbe d'une sonde de température", VERIFIEE, f"tension → de {f.mn / 10 - 273:.0f} à {f.mx / 10 - 273:.0f} °C"
    if symb:
        return (clair, *_symbole(nom, f, d))
    return clair, OUVERTE, "le contenu ne permet pas de trancher"
