"""Quel stage est la carto ouverte ? (origine, stage 1, 2, 3 ou 4)

MapGab cherche dans la bibliothèque le fichier d'ORIGINE du même logiciel (même n°, même taille, marqué origine),
puis compare les cartes de rôle connu (profil) : limiteur de couple, consigne / maxi turbo, rail, durée d'injection,
limiteur de fumée. Sans origine trouvée, il ne devine pas : « niveau inconnu ».

Repères (diesel, turbo d'origine pour les stages 1 et 2) :
  origine  : rien de notable
  stage 1  : couple +5 à +25 %, turbo jusqu'à ≈ +150 mbar
  stage 2  : couple +25 à +45 % ou turbo +150 à +400 mbar, dans les limites du turbo d'origine
  stage 3  : turbo au-delà de la limite du turbo d'origine, ou durée d'injection +15 % et plus (plus gros injecteurs)
  stage 4  : couple au-delà de +60 % ou turbo très au-delà de la limite d'origine (moteur préparé)
"""
import numpy as np

from . import profils as P


def origine(data, log=None):
    """(octets d'origine, chemin) du même logiciel dans la bibliothèque, ou (None, None)."""
    from . import biblio, formats
    sw = P.numero_logiciel(bytes(data))
    if not sw:
        return None, None
    db = biblio._db()
    rows = db.execute("SELECT chemin FROM fichiers WHERE logiciel=? AND est_ori=1 "
                      "AND COALESCE(taille_image, taille)=? LIMIT 40", (sw, len(data))).fetchall()
    meilleur, ecart_min = (None, None), None
    ref = np.frombuffer(bytes(data), dtype=np.uint8)
    for (chemin,) in rows:
        try:
            img, _, _ = formats.lire(chemin)
        except Exception:  # noqa
            continue
        if len(img) != len(data):
            continue
        ecart = int(np.count_nonzero(np.frombuffer(bytes(img), dtype=np.uint8) != ref))
        if ecart_min is None or ecart < ecart_min:
            meilleur, ecart_min = (bytes(img), chemin), ecart
    return meilleur


def _carte(cartes, adr):
    return next((c for c in cartes if min(c.offset, c.data_offset) <= adr < c.fin), None)


def _max(c, data):
    try:
        return float(c.lire(bytes(data)).max())
    except Exception:  # noqa
        return None


def comparer(data, ori, profil, cartes):
    """Écarts des cartes de rôle entre l'origine et la carto ouverte."""
    E = P.ECHELLES
    out = {}
    for role, ech in (("limiteur_couple", E["couple"]), ("consigne_turbo", E["turbo"]), ("turbo_max", E["turbo"]),
                      ("consigne_rail", E["rail"]), ("duree_injection", E["duree"])):
        for adr in P.adresses(profil, role)[:1]:
            c = _carte(cartes, adr)
            if c is None:
                continue
            a, b = _max(c, ori), _max(c, data)
            if a and b:
                out[role] = {"origine": round(a * ech, 1), "carto": round(b * ech, 1),
                             "pct": round((b - a) / a * 100, 1), "delta": round((b - a) * ech, 1)}
    fumees = []
    for adr in P.adresses(profil, "limiteur_fumee"):
        c = _carte(cartes, adr)
        if c is None:
            continue
        try:
            o, v = c.lire(bytes(ori)).astype(float), c.lire(bytes(data)).astype(float)
            ch = o != v                           # zones modifiées par le stage seulement
            if ch.any():
                fumees.append((float(o[ch].min()), float(v[ch].min())))
        except Exception:  # noqa
            pass
    if fumees:
        a, b = min(f[0] for f in fumees), min(f[1] for f in fumees)
        out["lambda_mini"] = {"origine": round(a * E["lambda"], 3), "carto": round(b * E["lambda"], 3)}
    return out


def classer(ecarts, moteur):
    """Niveau de stage d'après les écarts (voir repères en tête du module)."""
    couple = (ecarts.get("limiteur_couple") or {}).get("pct", 0)
    turbo = max((ecarts.get("consigne_turbo") or {}).get("delta", 0), (ecarts.get("turbo_max") or {}).get("delta", 0))
    turbo_carto = max((ecarts.get("consigne_turbo") or {}).get("carto", 0), (ecarts.get("turbo_max") or {}).get("carto", 0))
    duree = (ecarts.get("duree_injection") or {}).get("pct", 0)
    lim_turbo = moteur.get("turbo_max_mbar", 2600)
    if couple > 60 or turbo_carto > lim_turbo + 400:
        return "4"
    if turbo_carto > lim_turbo + 100 or duree >= 15:
        return "3"
    if couple >= 25 or turbo >= 150:
        return "2"
    if couple >= 5 or turbo >= 40 or (ecarts.get("consigne_rail") or {}).get("pct", 0) >= 3:
        return "1"
    if not ecarts:
        return None
    return "origine"


def detecter(data, profil, cartes, ori=None, nom=None):
    """{niveau, ecarts, origine (nom), raison}. niveau None = pas d'origine trouvée ou cartes non identifiées."""
    from pathlib import Path
    ori, chemin = (ori, nom) if ori is not None else origine(data)
    if ori is None:
        return {"niveau": None, "raison": "fichier d'origine du même logiciel absent de la bibliothèque"}
    if ori == bytes(data):
        return {"niveau": "origine", "origine": Path(chemin).name, "ecarts": {}, "raison": "identique à l'origine"}
    ecarts = comparer(data, ori, profil, cartes)
    if not ecarts:
        return {"niveau": None, "origine": Path(chemin).name,
                "raison": "cartes de stage pas encore identifiées dans le profil (onglet Profil / Identification)"}
    return {"niveau": classer(ecarts, profil["moteur"]), "origine": Path(chemin).name, "ecarts": ecarts}


def texte(d):
    n = d.get("niveau")
    if n is None:
        return f"Niveau de stage inconnu ({d.get('raison', '')})"
    e = d.get("ecarts") or {}
    bouts = []
    if "limiteur_couple" in e:
        bouts.append(f"couple {e['limiteur_couple']['pct']:+.0f} %")
    t = e.get("turbo_max") or e.get("consigne_turbo")
    if t:
        bouts.append(f"turbo {t['delta']:+.0f} mbar")
    if "consigne_rail" in e:
        bouts.append(f"rail {e['consigne_rail']['pct']:+.0f} %")
    if "lambda_mini" in e:
        bouts.append(f"lambda mini {e['lambda_mini']['origine']} → {e['lambda_mini']['carto']}")
    nom = "carto d'origine" if n == "origine" else f"stage {n}"
    return f"Carto détectée : {nom}" + (f" ({', '.join(bouts)})" if bouts else "") + \
        (f" — comparée à l'origine {d['origine']}" if d.get("origine") else "")
