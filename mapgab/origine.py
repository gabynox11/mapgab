"""La carto ouverte est-elle vraiment d'origine ? MapGab prévient, il n'interdit rien.

Une carto déjà modifiée prise pour une origine fausse tout : le banc se cale sur elle (un stage 2 affiché à la puissance
d'origine) et un stage appliqué dessus additionne deux réglages. On cherche donc la vraie origine du même logiciel, dans
« fichiers/origine » d'abord, puis dans la bibliothèque, et on compare les seules cartes qui font la puissance."""
import json
import re
from pathlib import Path

import numpy as np

from . import profils as P

ROLES_STAGE = ("demande_conducteur", "limiteur_couple", "limiteur_fumee", "consigne_turbo", "turbo_max",
               "consigne_rail", "duree_injection")
NOM_MODIF = re.compile(r"stage|mapgab|davinci|tun(ing|ed)|remap|perf|sans_checksum|_mod\b|_mod_|modif", re.I)


def _carte(cartes, adr):
    return next((c for c in cartes if min(c.offset, c.data_offset) <= adr < c.fin), None)


def cartes_stage(profil, cartes):
    vues = {}
    for r in ROLES_STAGE:
        for a in P.adresses(profil or {}, r):
            c = _carte(cartes, a)
            if c is not None:
                vues.setdefault(c.offset, (r, c))
    return list(vues.values())


def _poussee(data, cs):
    """Plus c'est haut, plus la carto est poussée : la vraie origine est la plus sage des candidates."""
    s = 0.0
    for r, c in cs:
        m = c.lire(data).astype(float)
        s += (-1 if r == "limiteur_fumee" else 1) * float(m.mean()) / max(1.0, float(np.abs(m).max()))
        if r in ("limiteur_couple", "consigne_turbo"):
            s += float(m.sum()) / 1e5
    return s


def _journal(chemin):
    if not chemin:
        return None
    p = Path(chemin)
    base = re.sub(r"_chk_ok", "", p.name, flags=re.I)
    for n in {p.name, base}:
        for s in ("", ".Bin", ".bin"):
            f = p.with_name(n + s + ".journal.json")
            if f.exists():
                try:
                    j = json.loads(f.read_text(encoding="utf-8"))
                    return j.get("source") or "?", next((str(x["source"]) for x in j.get("modifs", [])
                                                         if str(x.get("source", "")).startswith("stage")), None)
                except (OSError, ValueError, AttributeError):
                    return "?", None
    return None, None


def analyser(data, chemin, profil, cartes, sw, origine_dir, chercher_biblio=True):
    """{etat, origine (octets|None), nom, roles, niveau, texte}
    etat : origine (identique) | proche (réglages de puissance d'origine, autre chose a changé) | modifiee |
           douteuse (pas d'origine pour comparer, mais le nom ou le journal dit modifiée) | inconnue"""
    from .expertise import MARQUES_MODIF, _meme_logiciel
    data = bytes(data)
    cs = cartes_stage(profil, cartes)
    cand = []
    for p in sorted(Path(origine_dir).glob("*")) if Path(origine_dir).is_dir() else []:
        if p.is_file() and not MARQUES_MODIF.search(p.name) and _meme_logiciel(p, sw, len(data)):
            cand.append((p.read_bytes(), p.name))
    moi = Path(chemin).name if chemin else ""
    autres = [x for x in cand if x[1] != moi]
    if not autres and chercher_biblio:
        try:
            from . import niveau_stage as NS
            o, c = NS.origine(data)
            if o is not None and Path(c).name != moi:
                autres = [(o, Path(c).name)]
        except Exception:  # noqa — bibliothèque absente : on fait sans
            pass
    source, niveau = _journal(chemin)
    marque = bool(source) or bool(moi and NOM_MODIF.search(moi))
    r = {"etat": "inconnue", "origine": None, "nom": None, "roles": [], "niveau": None}
    if autres:
        # la candidate la plus sage ; à égalité, la plus proche du fichier ouvert
        a = np.frombuffer(data, np.uint8)
        ecart = lambda d: int((np.frombuffer(d, np.uint8) != a).sum())
        ori, nom = min(autres, key=lambda x: (round(_poussee(x[0], cs), 6) if cs else 0, ecart(x[0])))
        roles = sorted({P.ROLES[k][0] for k, c in cs if (c.lire(ori) != c.lire(data)).any()})
        if ori == data:
            r.update(etat="origine", origine=ori, nom=nom)
        elif not cs:
            r.update(etat="douteuse" if marque else "inconnue")
        elif not roles:
            r.update(etat="proche", origine=ori, nom=nom)
        elif _poussee(data, cs) < _poussee(ori, cs) and not marque:
            r.update(etat="inconnue")                 # plus sage que l'autre : c'est sans doute elle, l'origine
        else:
            r.update(etat="modifiee", origine=ori, nom=nom, roles=roles, niveau=niveau)
    elif marque:
        r.update(etat="douteuse", nom=source if source and source != "?" else None)
    r["texte"] = texte(r)
    return r


def texte(r):
    e = r["etat"]
    if e == "modifiee":
        n = f"{r['niveau']} d'après son journal, " if r.get("niveau") else ""
        return (f"Carto déjà modifiée ({n}comparée à ton origine « {r['nom']} »). Un stage appliqué dessus s'ajoute à celui "
                f"qui y est déjà : le résultat risque d'être faux ou trop poussé. À éviter : pars plutôt de « {r['nom']} ».")
    if e == "douteuse":
        o = f" Son origine d'après le journal : « {r['nom']} »." if r.get("nom") else ""
        return ("Cette carto semble déjà modifiée, et je n'ai pas son origine pour comparer : les chevaux affichés peuvent "
                "être faux." + o + " Mets la lecture d'origine dans MapGab avant de faire un stage.")
    if e == "inconnue":
        return ("Je n'ai pas d'autre fichier pour vérifier que cette carto est d'origine : je la considère comme telle. "
                "Si elle a déjà été modifiée, les résultats seront faux.")
    if e == "proche":
        return f"Réglages de puissance identiques à l'origine « {r['nom']} » (d'autres zones ont changé)."
    return f"Carto d'origine (identique à « {r['nom']} »)."


AVERTIR = ("modifiee", "douteuse")
