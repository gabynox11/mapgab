"""Mode « Éthanol » (essence seulement) : carto réglée pour le mélange réellement mis dans le réservoir.

Le conducteur choisit la part d'E85 dans son plein (0 à 100 %). L'E85 de la pompe ne contient pas 85 % d'éthanol toute
l'année (65–75 % l'hiver, 75–85 % l'été) et l'essence en contient déjà (E5, E10) : le taux réel est calculé d'abord.
Règles :
- calcul toujours refait depuis le fichier ouvert : changer de pourcentage ne s'ajoute jamais au réglage précédent ;
- le carburant en plus est mis à UN seul endroit (constante, ou cartes de temps d'injection), jamais deux ;
- une carte n'est touchée que si elle est nommée par une définition ou désignée par l'utilisateur ;
- l'allumage n'est pas touché ici : il se règle après un log sain, pas en même temps que la richesse."""
import re

import numpy as np

AFR_ESSENCE, AFR_ETHANOL = 14.70, 9.008            # mélange idéal, en masse
E85 = {"hiver": (70, "hiver (65–75 % d'éthanol)"), "ete": (80, "été (75–85 % d'éthanol)")}
REFERENCE = 10                                     # l'origine est supposée réglée à l'essence E10
SONDE = 0.15                                       # correction de sonde encore confortable
SOURCE = "éthanol"

# rôle : (libellé, explication)
ROLES = {
    "constante": ("Constante carburant", "Convertit le carburant demandé en temps d'injection : elle corrige tout d'un coup. Sur les Siemens, le démarreur a ses cartes à part, réglées en plus."),
    "injection": ("Temps d'injection de base", "Temps d'ouverture des injecteurs selon le régime et la charge."),
    "preinjection": ("Démarrage à froid : première giclée", "Première impulsion de carburant, avant que le démarreur ne tourne (calculateurs Siemens)."),
    "demarrage": ("Démarrage à froid : quantité", "Temps d'injection pendant le démarreur, selon la température (calculateurs Siemens)."),
    "demarrage_facteur": ("Démarrage à froid : facteur", "Coefficient d'enrichissement au démarreur, selon la température (calculateurs Bosch)."),
    "apres": ("Juste après le démarrage", "Enrichissement des premières secondes, pour que le moteur ne cale pas."),
    "chauffe": ("Montée en température", "Enrichissement pendant que le moteur chauffe."),
    "parois": ("Mouillage des parois et reprises", "Carburant qui se dépose dans l'admission et complément à l'accélération (calculateurs Siemens)."),
}
NOMS = [
    ("constante", r"^(KRKTE|KRKATE)(_|\b)"),
    ("demarrage_facteur", r"^(FKSTT|KFFKSTT)(_|\b)"),      # KFWKSTT / KFWKSTN sont des pondérations : jamais touchées
    # FNSA / KFNSA (Bosch) ne servent qu'au redémarrage moteur chaud (60 à 120 °C) : laissées
    ("apres", r"^ip_(ti|fac)_c?ast\w*__"),
    ("chauffe", r"^(KFFWL|FWL)(_|\b)|^ip_(ti|fac)_wup\w*__"),
    ("preinjection", r"^ip_tipr_cst\w*__"),
    ("demarrage", r"^ip_ti_?cst\w*__"),
    ("parois", r"^ip_ti_(slow|fast)_wf\w*__|^ip_ti_pvs\w*__"),
    ("injection", r"^ip_tib\w*__|^ip_ti_tco_\d_(is|pl)_ivvt\w*__"),
]
FLEX = re.compile(r"ethanol|flex_?fuel|(?<![a-z])FFV(?![a-z])|(^|_)E85(_|\b)|(^|_)(eth|alc)_?(cont|conc|pct|ratio)", re.I)
# Enrichissement EN PLUS du carburant de base, pour un taux de 85 %, selon la température du moteur (°C). Courbes tirées de
# réglages publiés sur calculateur Siemens (démarrage franc constaté à 0 °C : ×2 au démarreur, ×2,5 en première giclée,
# base +30 %) et recoupées : HP Academy (×1,5 pour commencer, près du double par temps froid), SAE / Michigan Tech (×3 à −30 °C).
FROID_T = [-30, -20, -10, 0, 10, 20, 30, 45, 60]
FROID = {"preinjection": [.85, .85, .95, .92, .58, .30, .15, .08, .05],
         "demarrage": [1.0, .80, .65, .54, .25, .14, .08, .03, 0],
         "demarrage_facteur": [1.0, .80, .65, .54, .25, .14, .08, .03, 0],
         "apres": [.35, .35, .35, .32, .20, .12, .08, .03, 0],
         "chauffe": [.10, .10, .10, .08, .06, .04, .02, 0, 0]}
INTENSITE = {"doux": .6, "normal": 1.0, "fort": 1.4}


def besoin(e):
    """Carburant nécessaire par rapport à l'essence pure, pour e % d'éthanol."""
    return AFR_ESSENCE / (AFR_ESSENCE - (AFR_ESSENCE - AFR_ETHANOL) * e / 100)


def taux_reel(part, e85=80, essence=10):
    """Éthanol réel (%) pour `part` % d'E85 dans le plein."""
    return part / 100 * e85 + (1 - part / 100) * essence


def _e85(saison, mesure=None):
    if mesure is not None:
        if not 50 <= mesure <= 100:
            raise ValueError("Taux d'éthanol de l'E85 mesuré : entre 50 et 100 %")
        return float(mesure)
    if saison not in E85:
        raise ValueError("Saison de l'E85 inconnue : hiver ou été")
    return float(E85[saison][0])


def calcul(part, saison="hiver", essence=10, mesure=None, ms=None, regime=None, part_actuelle=0):
    """Tout ce qu'il faut savoir avant de modifier : taux réel, carburant en plus, marge de mélange, injecteurs."""
    part, essence, part_actuelle = float(part), float(essence), float(part_actuelle or 0)
    if not 0 <= part <= 100 or not 0 <= part_actuelle <= 100:
        raise ValueError("Part d'E85 : entre 0 et 100 %")
    if essence not in (0, 5, 10):
        raise ValueError("Essence : E5 (SP98) ou E10")
    e85 = _e85(saison, mesure)
    t = taux_reel(part, e85, essence)
    k = besoin(t) / besoin(REFERENCE)
    # plage de mélange que la sonde peut encore rattraper avec cette carto (sans changer de carto)
    ok = [p for p in range(0, 101) if abs(besoin(taux_reel(p, e85, essence)) / besoin(t) - 1) <= SONDE]
    autre = E85["ete" if saison == "hiver" else "hiver"][0]
    ecart = (besoin(taux_reel(part, autre, essence)) / besoin(t) - 1) * 100
    r = {"part": part, "taux_reel": round(t, 1), "e85": e85, "facteur": round(k, 4), "carburant_pct": round((k - 1) * 100, 1),
         "melange_min": min(ok), "melange_max": max(ok), "autre_saison_pct": round(ecart, 1), "injecteurs": None, "conseils": []}
    if ms and regime:
        cycle = 120000 / float(regime)                                # un tir par cycle (deux tours)
        avant = float(ms) / cycle * 100
        ap = avant * besoin(t) / besoin(taux_reel(part_actuelle, e85, essence))
        r["injecteurs"] = {"avant": round(avant), "apres": round(ap),       # au-delà de 80 %, le débit n'est plus régulier
                           "etat": "bon" if ap <= 80 else "juste" if ap <= 90 else "trop petits"}
    if part >= 60:
        r["conseils"].append("Avec cette carto, plus de plein d'essence seule : le mélange serait trop riche. Pour revenir à l'essence, remets la carto d'origine.")
    if part > 0 and t > 50:
        r["conseils"].append("Au-delà de 50 % d'éthanol, un démarrage sous 0 °C reste difficile, même avec une bonne carto : baisse la part d'E85 par grand froid.")
    if part > 0:
        r["conseils"].append("Vidange plus rapprochée : sur petits trajets à froid, l'éthanol et l'eau passent dans l'huile.")
    if abs(ecart) >= 4:
        r["conseils"].append(f"L'E85 change avec la saison : avec le même plein l'autre saison, il faudrait {ecart:+.0f} % de carburant. Refais la carto si la sonde corrige trop.")
    if part > 0:
        r["conseils"].append("Durites, joints, pompe et filtre à essence doivent supporter l'éthanol ; change le filtre après les premiers pleins.")
    return r


def role_du_nom(nom):
    n = (nom or "").strip()
    return next((r for r, m in NOMS if re.search(m, n, re.I if m.startswith("^ip") else 0)), "")


class Valeur:
    """Valeur unique (constante) d'une définition, avec la même interface qu'une carte."""
    ny = nx = 1
    axe_x, axe_y, conv, conv_x, unite, unite_x = [0], [], None, None, "", ""

    def __init__(self, nom, offset, dt, conv=None, unite=""):
        self.nom, self.offset, self.data_offset, self.dt = nom, offset, offset, np.dtype(dt)
        self.conv, self.unite, self.fin = conv, unite, offset + self.dt.itemsize

    def lire(self, data):
        return np.frombuffer(bytes(data), self.dt, 1, self.offset).reshape(1, 1)

    def encoder(self, m):
        m = np.asarray(m, float)
        if self.dt.kind in "ui":
            i = np.iinfo(self.dt)
            m = np.clip(np.rint(m), i.min, i.max)
        return m.astype(self.dt).ravel().tobytes()


def constantes(D, data, base, ordre="<"):
    """Constantes carburant d'un A2L, d'un DAMOS ou d'un XDF (les définitions ne chargent d'habitude que les cartes et les courbes)."""
    from . import definitions as DF
    out = []
    if D and D.get("format") == "DAMOS":
        for e in D["entrees"].values():
            o = e["adr"] - base
            if e["type"] == 1 and role_du_nom(e["nom"]) == "constante" and 0 <= o < len(data) - 4:
                out.append(Valeur(e["nom"], o, DF._dt_dam(e.get("SPW"), ordre == "<"), DF._conv_dam(e.get("SPW"))[0], "ms/%"))
        return out
    if D and D.get("format") == "XDF":
        return [Valeur(c["nom"], c["adr"] - base, c["dt"], c["conv"], c["unite"]) for c in D.get("constantes", [])
                if role_du_nom(c["nom"]) == "constante" and 0 <= c["adr"] - base < len(data) - 4]
    if not D or D.get("format") != "A2L":
        return out
    for c in D["carac"]:
        if c["type"] != "VALUE" or role_du_nom(c["nom"]) != "constante":
            continue
        f = (D["layouts"].get(c["layout"]) or {}).get("FNC_VALUES")
        o = int(c["adr"]) - base
        if not f or f[1] not in DF.TYPES or not 0 <= o < len(data) - 8:
            continue
        gros = D["big"] if c["bo"] is None else c["bo"] in ("MSB_FIRST", "BIG_ENDIAN")
        cv, un = D["convs"].get(c["conv"], (None, ""))
        out.append(Valeur(c["nom"], o, (">" if gros else "<") + DF.TYPES[f[1]], cv, un))
    return out


def reperer(cartes, profil, consts=(), base=None):
    """{rôle: [cartes]} : celles désignées par l'utilisateur d'abord, sinon celles que la définition nomme."""
    out, tout = {}, list(consts) + list(cartes)
    for role, l in ((profil or {}).get("ethanol") or {}).items():
        for x in l:
            a = int(x["adresse"], 16)
            c = next((c for c in tout if a in (c.offset, c.data_offset)), None)
            if c is None and x.get("type") and base is not None and 0 <= a < len(base) - 4:
                c = Valeur(x.get("nom") or f"Valeur 0x{a:X}", a, x["type"])
            if c is not None and role in ROLES:
                out.setdefault(role, []).append(c)
    for c in tout:
        r = role_du_nom(c.nom)
        if r and r not in ((profil or {}).get("ethanol") or {}):
            out.setdefault(r, []).append(c)
    return out


def flex(noms, data=b""):
    """Le fichier semble-t-il prévu pour le flex fuel ? Un indice, jamais une preuve : le capteur ne se voit pas ici."""
    n = [x for x in noms if x and FLEX.search(x)]
    txt = re.search(rb"(?i)flex ?fuel|bioflex|biopower", bytes(data or b""))
    if len(n) >= 3:
        return {"etat": "probable", "texte": f"{len(n)} cartes parlent d'éthanol ({', '.join(n[:3])}…) : ce calculateur semble prévu pour le "
                "flex fuel. À confirmer (capteur monté, taux d'éthanol visible à la valise) avant d'y toucher."}
    if n or txt:
        return {"etat": "indice", "texte": "Un indice de flex fuel dans le fichier, pas assez pour conclure."}
    return {"etat": "non", "texte": "Aucune trace de flex fuel trouvée : carto fixe, réglée pour un seul mélange."
            + ("" if noms else " (Sans définition, MapGab ne peut pas en être certain.)")}


def _axe_temperature(ax, conv, unite):
    """Axe en °C si l'unité le dit, ou si l'échelle est celle d'une sonde (−48 à 143 °C sur 8 bits, par exemple) ; sinon None."""
    t = np.array([conv(float(v)) if conv else float(v) for v in ax], float)
    dit = re.search(r"°|grad|deg ?C|^C$", str(unite or ""), re.I)
    sonde = conv is not None and -60 <= float(conv(0.0)) <= -30 and .3 <= float(conv(1.0)) - float(conv(0.0)) <= 1.6
    return t if len(t) > 1 and (dit or sonde) and -60 <= t.min() < 25 and 15 < t.max() <= 200 else None


def _temperature(c):
    """(températures, côté) de la carte ; None si aucun axe n'est sûrement une température (la carte est alors laissée)."""
    x = _axe_temperature(c.axe_x, getattr(c, "conv_x", None), getattr(c, "unite_x", ""))
    if x is not None:
        return x, "x"
    if c.ny > 1:
        return _axe_temperature(c.axe_y, getattr(c, "conv_y", None), getattr(c, "unite_y", "")), "y"
    return None, "x"


def _froid(role, t, taux, force):
    return np.interp(t, FROID_T, FROID[role]) * max(0.0, taux - REFERENCE) / (85 - REFERENCE) * INTENSITE[force]


def _ecrire(data, ref, c, f, strict=True):
    """Multiplie la valeur RÉELLE par f (l'unité peut avoir un décalage), en partant toujours du fichier de référence."""
    brut = c.lire(bytes(ref)).astype(float)
    b = 0.0
    if getattr(c, "conv", None):
        o, u = float(c.conv(0.0)), float(c.conv(1.0))
        b = o / (u - o) if u != o else 0.0                    # réel = pas × (brut + b)
    m = (brut + b) * f - b
    if c.dt.kind in "ui":
        i = np.iinfo(c.dt)
        if strict and (np.rint(m) > i.max).any():
            raise ValueError(f"{c.nom} : la valeur dépasse ce que le calculateur peut stocker. Rien n'est modifié.")
    data[c.data_offset:c.fin] = c.encoder(m)
    ap = c.lire(bytes(data)).astype(float)
    v = lambda x: (c.conv(x) if getattr(c, "conv", None) else x)
    bute = c.dt.kind in "ui" and bool((np.rint(m) > np.iinfo(c.dt).max).any())
    return {"carte": c.nom, "max_avant": round(float(v(brut.max())), 4), "max_apres": round(float(v(ap.max())), 4),
            "cellules_changees": int((ap != brut).sum()), "bute": bute}


def appliquer(travail, base, roles, part, saison="hiver", essence=10, mesure=None, froid="normal"):
    """Écrit le réglage dans `travail` à partir de `base`. Tout ou rien. Renvoie (journal, calcul)."""
    if froid not in INTENSITE:
        raise ValueError("Démarrage à froid : doux, normal ou fort")
    r = calcul(part, saison, essence, mesure)
    principal = "constante" if roles.get("constante") else "injection" if roles.get("injection") else None
    if principal is None:
        raise ValueError("Carte de carburant pas encore identifiée (constante KRKTE ou temps d'injection de base). "
                         "Glisse un DAMOS, un A2L ou un map pack, ou donne son adresse.")
    if principal == "injection" and not roles.get("demarrage"):
        r["conseils"].insert(0, "Démarrage à froid non réglé : sa carte n'est pas identifiée. Moteur froid, le démarrage restera difficile.")
    if principal == "constante" and not (roles.get("demarrage_facteur") or roles.get("demarrage")):
        r["conseils"].insert(0, "Démarrage à froid : seulement le carburant de base, la carte de démarrage n'est pas identifiée.")
    copie, journal, vus = bytearray(travail), [], set()

    def pose(role, c, f, detail):
        if c.data_offset in vus:
            return
        vus.add(c.data_offset)
        if copie[c.data_offset:c.fin] != bytes(base)[c.data_offset:c.fin]:
            r["conseils"].insert(0, f"« {c.nom} » avait déjà été modifiée : le réglage éthanol la recalcule depuis le fichier ouvert.")
        x = _ecrire(copie, base, c, f, strict=role in ("constante", "injection"))
        if x.pop("bute"):
            r["conseils"].insert(0, f"« {c.nom} » est au maximum que le calculateur peut stocker : l'enrichissement à froid sera un peu moins fort que prévu.")
        x.update(role=ROLES[role][0], source=SOURCE, detail=detail, pourquoi=ROLES[role][1], adresse=hex(c.data_offset))
        journal.append(x)
    for c in roles[principal]:
        pose(principal, c, r["facteur"], f"{r['carburant_pct']:+.1f} % de carburant")
    if principal == "injection":                       # la constante corrige déjà ces cartes : jamais deux fois
        for c in roles.get("parois", []):
            pose("parois", c, r["facteur"], f"{r['carburant_pct']:+.1f} % de carburant")
    for role in FROID:
        if role == "demarrage_facteur" and principal != "constante":
            continue
        for c in roles.get(role, []):
            t, cote = _temperature(c)
            if t is None:
                r["conseils"].insert(0, f"« {c.nom} » laissée telle quelle : son axe de température n'est pas sûr.")
                continue
            # cartes en TEMPS d'injection (Siemens) : le calculateur les lit à la place du calcul normal, la constante n'y agit
            # pas ; elles reçoivent donc toujours le carburant de base. Cartes en FACTEUR : jamais
            temps = role in ("preinjection", "demarrage")
            f = (1 + _froid(role, t, r["taux_reel"], froid)) * (r["facteur"] if temps else 1.0)
            pose(role, c, f.reshape(-1, 1) if cote == "y" else f.reshape(1, -1), f"jusqu'à {(f.max() - 1) * 100:+.0f} % moteur froid")
    travail[:] = copie
    return journal, r
