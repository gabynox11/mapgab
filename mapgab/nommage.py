"""Nommer les cartes tout seul, avec un niveau de confiance : « sûr », « probable », ou rien du tout.

Un mauvais nom est pire que pas de nom : une carte n'est nommée que si ses dimensions, ses axes, ses valeurs et sa place
parmi ses voisines concordent. Règles écrites d'après la façon dont les EDC16 diesel common rail sont organisés, sans aucune
adresse ni donnée venue d'un DAMOS, d'un A2L ou d'un map pack. Ordre des preuves, de la plus forte à la plus faible :
log MapGab ou définition qui correspond au fichier > profil > règles de structure > forme apprise."""
import re

import numpy as np

SUR, PROBABLE, PISTE = "sûr", "probable", "piste"      # piste : nom de la bibliothèque que le contenu ne permet pas de vérifier
# clé : (nom, dossier du map pack, unité, facteur, rôle MapGab éventuel)
TYPES = {
    "demande_conducteur": ("Demande conducteur", "Couple", "Nm", 0.1, "demande_conducteur"),
    "limiteur_couple": ("Limiteur de couple", "Couple", "Nm", 0.1, "limiteur_couple"),
    "couple_vers_quantite": ("Conversion couple → gazole", "Injection", "mg/cp", 0.01, "couple_vers_quantite"),
    "limiteur_fumee": ("Limiteur de fumée (lambda)", "Fumée", "lambda", 0.001, "limiteur_fumee"),
    "limite_quantite_regime": ("Limite de gazole selon le régime", "Injection", "mg/cp", 0.01, None),
    "choix_mode": ("Choix du mode d'injection", "Injection", "", 1, None),
    "avance": ("Avance à l'injection", "Injection", "° vilebrequin", 0.0234375, None),
    "duree_injection": ("Durée d'injection", "Injection", "µs", 1, "duree_injection"),
    "ailettes": ("Ailettes du turbo", "Turbo", "%", 0.012207, None),
    "consigne_turbo": ("Pression turbo demandée", "Turbo", "mbar", 1, "consigne_turbo"),
    "turbo_max": ("Pression turbo maxi selon l'altitude", "Turbo", "mbar", 1, "turbo_max"),
    "consigne_rail": ("Pression de rail demandée", "Rail", "bar", 0.1, "consigne_rail"),
    "rail_temperature": ("Limite de rail selon la température", "Rail", "bar", 0.1, None),
    "rail_limite": ("Limite de rail selon la charge", "Rail", "bar", 0.1, None),
}


# pas de vrais noms : une carte confirmée sans fonction connue, ou une simple ressemblance
VAGUE = re.compile(r"confirmée WinOLS|\(variante\)|^CARTE_|^Carte \d")
MARQUE = re.compile(r" \[(sûr|probable|piste|prouvée par un log)\]$")      # niveau écrit dans le titre par nos map packs partagés


class _F:
    """Traits d'une carte, calculés une fois."""

    def __init__(self, c, data):
        v = np.asarray(c.lire(data)).astype(float)
        self.c, self.v = c, v
        self.n = (c.nx, max(c.ny, 1))
        self.x0, self.x1 = float(c.axe_x[0]), float(c.axe_x[-1])
        self.y0, self.y1 = (float(c.axe_y[0]), float(c.axe_y[-1])) if c.ny > 1 else (0., 0.)
        self.mn, self.mx = float(v.min()), float(v.max())
        self.plat = self.mn == self.mx
        self.regime = self.x0 <= 1300 and 3400 <= self.x1 <= 6500
        self.monte = float(np.mean(np.diff(v, axis=0) >= 0)) if c.ny > 1 else 0.
        self.charge = 5000 <= self.y1 <= 9000
        s = np.where(v > 32767, v - 65536, v)
        self.smn, self.smx = float(s.min()), float(s.max())


def _dans(v, a, b):
    return a <= v <= b


def _type(f):
    """Type possible d'après la carte seule (dimensions, axes, valeurs) — ou None."""
    a, b = f.n
    if b > 1 and f.regime and not f.plat:
        if a >= 12 and b >= 8:
            if _dans(f.y1, 8100, 10100) and f.x0 == 0 and f.y0 < 500 and _dans(f.mx, 2000, 8500) and f.mn <= 60 and f.monte > .9:
                return "demande_conducteur"
            if _dans(f.y0, 2500, 4500) and _dans(f.y1, 8000, 14000) and _dans(f.mn, 650, 1150) and _dans(f.mx, 1100, 3000):
                return "limiteur_fumee"
            if f.y0 <= 100 and _dans(f.y1, 2500, 5500) and f.mn <= 50 and _dans(f.mx, 5000, 12000) and f.monte > .95:
                return "couple_vers_quantite"
            if f.charge and _dans(f.mn, 850, 1250) and _dans(f.mx, 1900, 3200):
                return "consigne_turbo"
            if f.charge and _dans(f.mn, 1800, 5000) and _dans(f.mx, 13000, 20000):
                return "consigne_rail" if b >= 12 else "rail_limite"
            if f.charge and f.smn < 0 and f.smn > -1300 and _dans(f.smx, 500, 1800) and a == b == 16:
                return "avance"
        if _dans(f.y0, 400, 750) and _dans(f.y1, 1000, 1150) and _dans(f.mx, 1900, 3400) and f.mn >= 900:
            return "turbo_max"
        if a >= 10 and _dans(b, 6, 10) and f.charge and f.mn >= 5000 and _dans(f.mx, 13000, 20000):
            return "rail_limite"
    if 1 < b <= 10 and a <= 10 and not f.plat and f.x0 <= 2500 and 3000 <= f.x1 <= 6500:
        if _dans(f.y0, 2600, 3500) and _dans(f.y1, 3600, 4300) and f.mn >= 6000 and _dans(f.mx, 13000, 20000):
            return "rail_temperature"
    if b > 1 and f.plat and f.regime and _dans(f.y0, 400, 750) and _dans(f.y1, 1000, 1150) and _dans(f.mx, 1900, 3400):
        return "turbo_max"
    if b >= 12 and a >= 12 and not f.regime and _dans(f.x1, 14000, 21000) and f.mn <= 50 and _dans(f.mx, 1500, 6000) and _dans(f.y1, 6000, 13000) \
            and f.monte > .9:
        return "duree_injection"
    if f.n == (16, 16) and f.regime and f.charge and f.mx <= 8 and f.mn >= 0 and not f.plat:
        return "choix_mode"
    if b == 1 and a >= 8 and f.regime and _dans(f.x0, 0, 1300):
        v = f.v.ravel()
        if a >= 15 and v[0] < 2600 and _dans(f.mx, 2000, 6500) and v[-1] <= .5 * f.mx and _dans(int(np.argmax(v)), 2, a - 3):
            return "limiteur_couple"
        if a <= 16 and f.x0 >= 800 and f.mn >= 3000 and _dans(f.mx, 6500, 14000) and v[-1] == f.mn and not f.plat:
            return "limite_quantite_regime"
    return None


def _groupes(l, pas_max=0x700):
    """Cartes d'un même type rangées par paquets voisins."""
    out = []
    for f in sorted(l, key=lambda f: f.c.offset):
        if out and f.c.offset - out[-1][-1].c.offset <= pas_max:
            out[-1].append(f)
        else:
            out.append([f])
    return out


def par_structure(data, cartes):
    """{offset: {type, niveau, raison, rang, sur}} pour un EDC16 diesel common rail. Vide si la structure n'est pas celle-là."""
    from . import ailettes as AI
    data = bytes(data)
    F, par = [], {}
    for c in cartes:
        try:
            f = _F(c, data)
        except Exception:  # noqa
            continue
        F.append(f)
        t = _type(f)
        if t:
            par.setdefault(t, []).append(f)
    # repère : le début (pédale) et la fin (rail) de la zone de réglages, dans cet ordre dans tous les EDC16 common rail
    ail = AI.reconnaitre(data, cartes)
    ped = _groupes(par.get("demande_conducteur", []), 0x300)
    ped = [g for g in ped if len(g) >= 2] or ped[:1]
    n2q = par.get("couple_vers_quantite", [])
    turbo, rail = par.get("consigne_turbo", []), par.get("consigne_rail", [])
    if not ped or not turbo or not rail:
        return {}
    ped = min(ped, key=lambda g: g[0].c.offset)
    debut = ped[0].c.offset
    out = {}

    def pose(liste, t, niveau, raison):
        for i, f in enumerate(liste, 1):
            out.setdefault(f.c.offset, {"type": t, "niveau": niveau, "raison": raison, "rang": i, "sur": len(liste)})

    pose(ped, "demande_conducteur", SUR if len(ped) > 1 else PROBABLE, "régime × pédale, couple croissant"
         + (f", {len(ped)} cartes à la suite" if len(ped) > 1 else ", une seule trouvée"))
    fum = [f for f in par.get("limiteur_fumee", []) if f.c.offset > debut]
    q = [f for f in n2q if f.c.offset > debut and any(abs(f.c.offset - g.c.offset) < 0x3000 for g in fum)]
    if len(q) == 1:
        pose(q, "couple_vers_quantite", SUR, "régime × couple, quantité croissante, juste après le limiteur de fumée")
    else:
        pose(q, "couple_vers_quantite", PROBABLE, f"{len(q)} cartes possibles")
    if q:
        vrais = [f for f in fum if abs(f.c.offset - q[0].c.offset) < 0x1800 and f.mn < 1250]
        pose(vrais, "limiteur_fumee", SUR, "régime × masse d'air, valeurs de lambda, à côté de la conversion couple → gazole")
        cpl = [f for f in par.get("limiteur_couple", []) if 0x800 < q[0].c.offset - f.c.offset < 0x3800]
        if len(cpl) == 1:
            pose(cpl, "limiteur_couple", SUR, "courbe de couple selon le régime, qui retombe en haut, seule de cette forme")
        elif cpl:
            pose(cpl, "limiteur_couple", PROBABLE, f"{len(cpl)} courbes de couple possibles, un log pied au plancher tranche")
        lim = [f for f in par.get("limite_quantite_regime", []) if 0 < f.c.offset - q[0].c.offset < 0x3000]
        pose(lim, "limite_quantite_regime", PROBABLE, "courbe de quantité qui baisse à haut régime")
    dur = [f for f in par.get("duree_injection", []) if q and f.c.offset > q[0].c.offset]
    pose(dur, "duree_injection", SUR if len(dur) == 1 else PROBABLE,
         "pression de rail × quantité, temps croissant" + ("" if len(dur) == 1 else f" ({len(dur)} cartes possibles)"))
    ref = dur[0].c.offset if dur else turbo[0].c.offset
    av = [g for g in _groupes([f for f in par.get("avance", []) if f.c.offset < ref], 0x300) if len(g) >= 3]
    if av:
        g = min(av, key=lambda g: g[0].c.offset)
        pose(g, "avance", SUR if len(g) >= 5 else PROBABLE, f"{len(g)} cartes jumelles à la suite, régime × quantité, angles")
        mode = [f for f in par.get("choix_mode", []) if 0 < g[0].c.offset - f.c.offset < 0x1000]
        pose(mode[-1:], "choix_mode", PROBABLE, "petits numéros de mode, juste avant l'avance")
    if ail:
        pose([f for c in ail for f in F if f.c is c], "ailettes", SUR, f"{len(ail)} cartes toujours au même espacement, 0 à 75 %, avant le turbo")
    pmax = [p for p in par.get("turbo_max", []) if any(0 < p.c.offset - t.c.offset < 0x900 and p.mx >= t.mx * .95 for t in turbo)]
    tur = [f for f in turbo if any(0 < p.c.offset - f.c.offset < 0x900 for p in pmax)] if pmax else turbo
    pose(tur, "consigne_turbo", SUR if pmax and len(tur) <= 3 else PROBABLE, "régime × quantité, pression absolue"
         + (", juste avant la limite selon l'altitude" if pmax else ""))
    pm = [p for p in pmax if any(0 < p.c.offset - f.c.offset < 0x1000 for f in tur)]
    pose(pm[:1], "turbo_max", SUR, "régime × pression atmosphérique, juste après la pression demandée")
    fin = [f for f in rail if f.c.offset > tur[-1].c.offset] if tur else rail
    fin = max(_groupes(fin, 0x900), key=len) if fin else []
    pose(fin, "consigne_rail", SUR if 1 <= len(fin) <= 3 else PROBABLE, "régime × quantité, pression de rail, après le turbo")
    if fin:
        autour = lambda t, a, b: [f for f in par.get(t, []) if a <= f.c.offset - fin[0].c.offset <= b and f.c.offset not in out]
        pose(autour("rail_temperature", 0, 0x1200), "rail_temperature", PROBABLE, "régime × température, à la suite du rail")
        pose(autour("rail_limite", -0x1000, 0x1400), "rail_limite", PROBABLE, "régime × quantité, à la suite du rail")
    return out


def structure(data, cartes, reco=None):
    """Noms par la structure, complétés par le map pack partagé de ce logiciel. Logiciel sans pack dont les cartes ont déjà été
    apprises une à une : rien à supposer d'après la structure."""
    from . import packs as PK
    st = par_structure(data, cartes)
    try:
        pack = PK.structure(data, cartes)
    except Exception:  # noqa — pack abîmé : on fait sans
        pack = {}
    if pack:
        types = {x["type"] for x in st.values()}
        return {**{o: x for o, x in pack.items() if x["type"] not in types}, **st}
    return {} if sum("logiciel connu" in str(r.get("source")) for r in (reco or {}).values()) >= 8 else st


def role_du_nom(nom):
    """Rôle MapGab d'un nom donné par libelle(), ou None."""
    n = re.sub(r" \d+$", "", nom).replace("->", "→")
    return next((v[4] for v in TYPES.values() if v[0] == n), None)


def libelle(t, rang=1, sur=1):
    return TYPES[t][0] + (f" {rang}" if sur > 1 else "")


# ---------------- définition glissée (Damos, A2L, XDF, map pack) : correspond-elle vraiment à CE fichier ? ----------------
def concordance(defs, cartes, identique=False):
    """Compare les cartes placées par la définition à celles que MapGab trouve seul dans le fichier : celles qui tombent
    juste, et celles qui tombent de travers (à cheval sur une carte réelle).
    Renvoie (état, cartes gardées) : correspond | proche (seulement ce qui tombe juste) | non | inverifiable."""
    if identique:                                             # identifiant interne du fichier retrouvé
        return "correspond", list(defs)
    import bisect
    seules = sorted((c for c in cartes if c.ny > 1), key=lambda c: c.offset)
    debuts, bon, faux = [c.offset for c in seules], [], 0
    for d in defs:
        if d.nx < 4 or d.ny < 4:
            continue
        i = bisect.bisect_right(debuts, d.data_offset) - 1
        c = seules[i] if i >= 0 and d.data_offset < seules[i].fin else None
        if c is not None and d.data_offset in (c.offset, c.data_offset) and {d.nx, d.ny} == {c.nx, c.ny}:
            bon.append(d)
        elif c is not None or (i + 1 < len(seules) and d.fin > seules[i + 1].offset):
            faux += 1
    n = len(bon) + faux
    if n < 5:                                                 # trop peu de repères : les axes lus aux adresses annoncées
        lus = [a for d in defs for a in (list(d.axe_x), list(d.axe_y)) if len(a) >= 4 and a != list(range(len(a)))]
        if len(lus) >= 5 and sum(all(p < q for p, q in zip(a, a[1:])) for a in lus) < .8 * len(lus):
            return "non", []
        return "inverifiable", list(defs)                     # appliquée, mais seulement « probable »
    if len(bon) >= .7 * n:
        return "correspond", list(defs)
    if len(bon) >= max(5, .15 * n):
        return "proche", bon
    return "non", []


# ---------------- tout réunir ----------------
def nommer(data, cartes, profil, reco, defs=(), def_etat="", def_nom="", profil_sur=False):
    """{offset: {nom, type, role, niveau, raison, dossier, unite, facteur}} — cartes : celles trouvées par MapGab."""
    from . import pistes as PI, profils as P
    out, pris = {}, set()

    def pose(off, nom, niveau, raison, t="", role=""):
        T = TYPES.get(t or role or "")
        out.setdefault(off, {"nom": nom, "type": t, "role": role or (T[4] if T else "") or "", "niveau": niveau, "raison": raison,
                             "dossier": T[1] if T else "Identifiées", "unite": T[2] if T else "", "facteur": T[3] if T else 1})

    st = structure(data, cartes, reco)
    surs = {c.data_offset for c in cartes if st.get(c.offset, {}).get("niveau") == SUR}
    for d in defs:
        conf = getattr(d, "confiance", 1) or 1
        ok = def_etat == "correspond" and conf >= .9 and getattr(d, "niveau", SUR) == SUR
        if not ok and d.data_offset in surs:                  # une définition d'à côté ne corrige pas un nom sûr
            continue
        pose(d.offset, d.nom, SUR if ok else PROBABLE, f"définition {def_nom}" + ("" if ok else " (version proche ou non vérifiée)"),
             role=((reco or {}).get(d.offset) or {}).get("role") or "")
        pris.add(d.data_offset)
    libres = [c for c in cartes if c.data_offset not in pris]
    par = {c.offset: c for c in libres}
    for off, r in (reco or {}).items():
        src = str(r.get("source", ""))
        if off in par and r.get("nom") and (src == "log" or "certifié" in src):
            pose(off, r["nom"], SUR, "prouvée par ton log" if src == "log" else "prouvée par un log MapGab partagé", role=r.get("role") or "")
    for off, x in st.items():
        if off in par:
            pose(off, libelle(x["type"], x["rang"], x["sur"]), x["niveau"], x["raison"], t=x["type"])
    for role in P.ROLES:
        adrs = P.adresses(profil or {}, role)
        for i, a in enumerate(adrs, 1):
            c = par.get(a) or next((c for c in libres if c.data_offset == a), None)
            if c:
                pose(c.offset, P.ROLES[role][0].split(" (")[0] + (f" {i}" if len(adrs) > 1 else ""), SUR if profil_sur else PROBABLE,
                     "profil du véhicule", t=role if role in TYPES else "", role=role)
    for off, r in (reco or {}).items():
        src, nom, conf = str(r.get("source", "")), r.get("nom") or "", r.get("confiance", 0)
        if r.get("non_confirme") and src.startswith("forme (apprise") and off in par and off not in out and not st:
            pose(off, nom, PISTE, "apprise par un seul autre utilisateur : à vérifier avant d'y toucher")
            continue
        if off not in par or off in out or not nom or r.get("non_confirme") or VAGUE.search(nom) or st and src.startswith(("forme", "structure")):
            continue
        if not PI.SOURCES.match(src):
            if conf >= (.95 if st else .9):
                pose(off, nom, PROBABLE, src or "bibliothèque", role=r.get("role") or "")
            continue
        fr, verdict, pourquoi = PI.lire(nom, _F(par[off], data))        # WinOLS, ECM, autre logiciel : une piste à vérifier
        ailleurs = src.startswith(("A2L", "DAMOS", "XDF", "KP"))        # nom repris d'un autre logiciel : seulement s'il est vérifié
        d_ou = f"nom repris de la bibliothèque ({'WinOLS' if 'winols' in src else 'ECM' if 'ecm' in src else 'autre logiciel'} : {nom})"
        if verdict == PI.ECARTEE:
            if conf >= .9 and not ailleurs:
                out[off] = {"nom": f"Carte {par[off].nx}×{par[off].ny} à identifier", "type": "", "role": "", "niveau": "",
                            "raison": f"nom « {nom} » écarté : {pourquoi}", "dossier": "Détectées (à identifier)", "unite": "", "facteur": 1}
        elif verdict == PI.OUVERTE:
            if conf >= (.95 if st else .9) and not ailleurs:
                pose(off, fr, PISTE, f"{pourquoi} ; {d_ou}", role=r.get("role") or "")
        elif conf >= .8 and not (ailleurs and verdict != PI.VERIFIEE):
            pose(off, fr, PROBABLE, f"{pourquoi} ; {d_ou}", role=(r.get("role") or "") if verdict in (PI.VERIFIEE, PI.AXE) else "")
    return out


NON_LOGGABLES = {"turbo_max": "elle n'agit pas en conduite normale", "duree_injection": "elle ne se lit pas dans un log"}


def bilan(noms, roles_ok):
    """Résumé court pour l'écran : ce qui est nommé, ce qui manque ou reste à confirmer pour un stage, et ce qu'un log peut
    trouver."""
    from .identlog import STAGES_ROLES
    from .profils import ROLES
    n = {k: sum(x["niveau"] == k for x in noms.values()) for k in (SUR, PROBABLE, PISTE)}
    lib = lambda l: [ROLES[r][0].split(" (")[0] for r in l]
    m1, m2 = ([r for r in STAGES_ROLES[s] if r not in roles_ok] for s in "12")
    doute = [r for r in STAGES_ROLES["2"] if r in roles_ok and not any(x["role"] == r and x["niveau"] == SUR for x in noms.values())]
    log = [r for r in m2 + doute if r not in NON_LOGGABLES]
    t = f"{sum(n.values())} cartes nommées : {n[SUR]} sûres, {n[PROBABLE]} probables" + (f", {n[PISTE]} simple{'s' if n[PISTE] > 1 else ''} piste{'s' if n[PISTE] > 1 else ''}." if n[PISTE] else ".")
    if doute:
        t += " Pour un stage, seulement probable : " + ", ".join(lib(doute)).lower() + "."
    if not m2 and doute:
        pass
    elif not m2:
        t += " Tout ce qu'il faut pour un stage 1 ou 2 est identifié."
    else:
        t += (" Pour un stage 1, il manque : " + ", ".join(lib(m1)).lower() + ".") if m1 else " Le stage 1 est possible."
        reste = [r for r in m2 if r not in m1]
        t += (" Pour un stage 2, il manque" + (" aussi" if m1 else "") + " : " + ", ".join(lib(reste)).lower() + ".") if reste else ""
    for r in m2:
        if r in NON_LOGGABLES:
            t += f" {lib([r])[0]} : un log ne suffit pas, {NON_LOGGABLES[r]}."
    return {"sures": n[SUR], "probables": n[PROBABLE], "pistes": n[PISTE], "manque": lib(m2), "doute": lib(doute), "doute_roles": doute, "log": lib(log), "texte": t}
