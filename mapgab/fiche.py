"""Fiche technique du véhicule cherchée sur Internet : puissance, couple, cylindrée, régimes, code moteur, années.
Une valeur n'est retenue que si au moins deux pages différentes la donnent ; sinon elle reste « à confirmer ».
Elle ne remplit le profil que là où rien n'a été saisi à la main (les valeurs indiquées par l'utilisateur priment)."""
import re
from collections import Counter, defaultdict
from urllib.parse import urlparse

SITES_FIABLES = ("fiches-auto.fr", "auto-data.net", "ultimatespecs.com", "caradisiac.com", "largus.fr", "autotitre.com",
                 "automobile-catalog.com", "lacentrale.fr", "autoplus.fr", "turbo.fr", "volkswagen", "alfaromeo",
                 "fiat", "lancia", "peugeot", "renault", "wikipedia.org", "carfolio.com", "motorbase", "autodata")
CH = re.compile(r"\b(\d{2,3})\s*(?:ch|cv|hp|ps)\b", re.I)
KW = re.compile(r"\b(\d{2,3})\s*kw\b", re.I)
NM = re.compile(r"\b(\d{3})\s*n[.\s]?m\b", re.I)
CM3 = re.compile(r"\b(\d{3,4})\s*(?:cm3|cm³|cc|cm 3)\b", re.I)
TRMIN = re.compile(r"(?:à|a|@)\s*(\d{4})(?:\s*[-–]\s*(\d{4}))?\s*(?:tr|rpm|t/min)", re.I)
ANNEES = re.compile(r"\b(19[89]\d|20[0-3]\d)\s*[-–à]\s*(19[89]\d|20[0-3]\d)\b")
CODE_VAG = re.compile(r"\b(C[A-Z]{3}|B[A-Z]{2}|A[A-Z]{2}|D[A-Z]{3})\b")


def _proches(t, centre, regex, rayon=90):
    """Valeurs de « regex » trouvées près de chaque mention de la puissance (évite de mélanger les versions)."""
    out = []
    for m in re.finditer(rf"\b{centre}\s*(?:ch|cv|hp|ps)\b", t, re.I):
        out += [x.group(1) for x in regex.finditer(t[max(0, m.start() - rayon): m.end() + rayon])]
    return out


def chercher(v, log=print):
    """v : véhicule déduit (marque, modele, moteur, cylindree, puissance). Renvoie la fiche avec ses sources."""
    from . import web
    marque, modele = (v.get("marque") or "").title(), (v.get("modele") or "").title()
    if not marque:
        return None
    moteur = v.get("moteur") or (f"{v['cylindree'] / 1000:.1f}" if v.get("cylindree") else "")
    carbu = {"diesel": "diesel", "essence": "essence"}.get(v.get("carburant") or "", "")
    p = v.get("puissance")
    requete_base = " ".join(x for x in (marque, modele, moteur, f"{p} ch" if p else "", carbu) if x)
    requetes = [f"{requete_base} fiche technique couple Nm", f"{requete_base} puissance couple cylindrée"]
    textes = []                                   # (domaine, texte)
    for q in requetes:
        try:
            res = web.rechercher(q, 10)
        except Exception:  # noqa
            res = []
        for r in res if isinstance(res, list) else []:
            textes.append((urlparse(r.get("url", "")).netloc, f"{r.get('titre', '')} {r.get('extrait', '')}", r.get("url")))
    # lit en plus les deux premières pages de sites de fiches techniques
    lues = 0
    for dom, _, url in list(textes):
        if lues >= 2 or not any(s in dom for s in SITES_FIABLES):
            continue
        page = web.lire_page(url, 0, 6000)
        if page.get("texte"):
            t = page["texte"]
            if p:                                 # seulement les passages qui parlent de cette version
                t = " ".join(t[max(0, m.start() - 200): m.end() + 200] for m in re.finditer(rf"\b{p}\s*(?:ch|cv)", t, re.I))
            textes.append((dom, t, url))
            lues += 1
    from . import base_vehicules as BV
    base = BV.fiche(v.get("marque"), v.get("modele"), v.get("cylindree"), p, v.get("carburant"), v.get("annee"))
    if not textes and not base:
        log("Fiche technique : rien dans la base hors ligne ni sur Internet")
        return None

    votes = defaultdict(Counter)                  # champ → valeur → nombre de sites différents
    vus = defaultdict(set)

    def voter(champ, val, dom):
        if val and (champ, val, dom) not in vus[champ]:
            vus[champ].add((champ, val, dom))
            votes[champ][val] += 1

    for dom, t, _ in textes:
        if modele and modele.split()[0].lower() not in t.lower() and marque.lower() not in t.lower():
            continue
        if not p:
            for x in CH.findall(t):
                voter("puissance_ch", int(x), dom)
            for x in KW.findall(t):
                voter("puissance_ch", round(int(x) * 1.36), dom)
    if base:                                      # la base hors ligne compte comme une source (elle a des erreurs)
        for k in ("puissance_ch", "couple_nm", "cylindree_cm3") if not p else ("couple_nm", "cylindree_cm3"):
            if base.get(k) and (k != "puissance_ch" or len(base["puissances_possibles"]) == 1):
                voter(k, base[k], "base hors ligne")
    puissance = p or (votes["puissance_ch"].most_common(1)[0][0] if votes["puissance_ch"] else None)
    if puissance:
        for dom, t, _ in textes:
            for x in _proches(t, puissance, NM):
                if 80 <= int(x) <= 900:
                    voter("couple_nm", int(x), dom)
            for x in _proches(t, puissance, CM3, 160):
                if 600 <= int(x) <= 6500:
                    voter("cylindree_cm3", int(x), dom)
            for m in re.finditer(rf"\b{puissance}\s*(?:ch|cv)(?:(?!\d{{3}}\s?n[.\s]?m)[^.]){{0,30}}?{TRMIN.pattern}", t, re.I):
                voter("regime_puissance", int(m.group(1)), dom)
            for m in re.finditer(rf"\d{{3}}\s*n[.\s]?m[^.]{{0,25}}?{TRMIN.pattern}", t, re.I):
                voter("regime_couple", f"{m.group(1)}-{m.group(2)}" if m.group(2) else m.group(1), dom)
            for a, b in ANNEES.findall(t):
                voter("annees", f"{a}-{b}", dom)
            if marque.upper() in ("Volkswagen".upper(), "AUDI", "SEAT", "SKODA"):
                for c in CODE_VAG.findall(t):
                    voter("code_moteur", c, dom)

    fiche, a_confirmer = {}, {}
    for champ, c in votes.items():
        val, n = c.most_common(1)[0]
        if isinstance(val, int):              # 249 et 250 Nm, 1598 et 1600 cm³ : même valeur à 2 % près
            n = sum(k for v_, k in c.items() if isinstance(v_, int) and abs(v_ - val) <= max(2, val * 0.02))
        (fiche if n >= 2 else a_confirmer)[champ] = val
    if p:
        fiche["puissance_ch"] = p
    sources = sorted({u for _, _, u in textes if u})[:6]
    if base:
        sources.insert(0, f"base hors ligne vehicle-makes-models (ODbL) : {', '.join(base['versions'][:3])}")
        for k in ("cylindres",):
            if base.get(k):
                a_confirmer.setdefault(k, base[k])
        a_confirmer.setdefault("generations", base["generations"][:3])
        if not p and len(base["puissances_possibles"]) > 1:
            a_confirmer["puissances_possibles"] = base["puissances_possibles"]
    r = {"valeurs": fiche, "a_confirmer": a_confirmer, "sources": sources, "requete": requete_base}
    morceaux = [f"{k} {v_}" for k, v_ in fiche.items()]
    log("Fiche technique : " + (", ".join(morceaux) if morceaux else "rien de concordant")
        + (f" — à confirmer : {a_confirmer}" if a_confirmer else ""))
    return r


CHAMPS_PROFIL = {"puissance_ch": "puissance_origine_ch", "couple_nm": "couple_origine_nm", "cylindree_cm3": "cylindree_cm3"}


def completer_profil(profil, fiche, defaut):
    """Remplit le moteur du profil avec la fiche, sans écraser ce que l'utilisateur a saisi.
    Renvoie la liste des champs remplis."""
    if not fiche:
        return []
    m = profil.setdefault("moteur", dict(defaut))
    auto = m.setdefault("rempli_par_internet", {})
    faits = []
    for k, champ in CHAMPS_PROFIL.items():
        val = fiche["valeurs"].get(k)
        if val is None:
            continue
        actuel = m.get(champ)
        libre = actuel in (None, 0, "") or (actuel == defaut.get(champ) and champ not in auto) or auto.get(champ) == actuel
        if libre and actuel != val:
            m[champ] = val
            auto[champ] = val
            faits.append(f"{champ} = {val}")
    if m.get("nom", "").startswith(defaut.get("nom", "")[:6]) and fiche["requete"]:
        m["nom"] = fiche["requete"]
    m["fiche_internet"] = {k: fiche[k] for k in ("valeurs", "a_confirmer", "sources")}
    return faits
