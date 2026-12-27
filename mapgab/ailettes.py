"""Ailettes du turbo (géométrie variable) : réglage calculé tout seul à partir de l'essai sur route.

Les vraies préparations y ajoutent environ 2 points en forte charge, quand le turbo peine à atteindre la pression demandée ;
on les baisse quand il la dépasse. Plus la valeur est haute, plus les ailettes se ferment et plus la pression monte.
Sans mesure, rien n'est touché ; si tout va bien non plus. Au moindre doute (cartes non reconnues, carto d'origine, panne
probable), MapGab explique et ne corrige pas."""
import numpy as np

POINT = 0.012207                 # % par unité
CALME = 100                      # mbar : en dessous, le turbo suit bien
PLUS, MOINS = 2.0, 3.0           # points au plus par correction
TOTAL_PLUS, TOTAL_MOINS = 3.0, 6.0   # points au plus par rapport à l'origine
PANNE = 300                      # mbar manquants : fuite ou panne, pas un réglage


def reconnaitre(data, cartes):
    """Les 4 ou 5 cartes d'ailettes des EDC16 common rail : 16×16, 0 à 75 %, espacées toujours pareil. Sinon : aucune."""
    data, l, vus = bytes(data), [], set()
    for c in sorted(cartes, key=lambda c: c.offset):
        if c.offset in vus or (c.nx, c.ny) != (16, 16) or not 3500 <= c.axe_x[-1] <= 6000 or not 3000 <= c.axe_y[-1] <= 10000:
            continue
        v = np.asarray(c.lire(data)).astype(float)
        if 5700 <= v.max() <= 7400 and 1500 <= v.min() <= 4300 and (v[2] != v[-3]).any() and v[-1][-1] < v[-1][0]:
            vus.add(c.offset)
            l.append(c)
    for i in range(len(l) - 3):
        pas = [l[i + k + 1].offset - l[i + k].offset for k in range(3)]
        if pas in ([0x488, 0x288, 0x244], [0x244, 0x244, 0x288]):
            fin = i + 4 + (pas[0] == 0x244 and len(l) > i + 4 and l[i + 4].offset - l[i + 3].offset == 0x244)
            return l[i:fin]
    return []


def _r(etat, texte="", zones=()):
    return {"etat": etat, "texte": texte, "zones": list(zones)}


def proposer(tr, data, cartes, org, turbo_max, banc_pts=None):
    """Que faire après l'essai turbo ? etat : attente | bon | pret | doute (ne corrige pas, dit pourquoi)."""
    utiles = [x for x in tr if x["de"] >= 2000]
    ok = [x for x in utiles if x["etat"] == "ok"]
    if not utiles or len(ok) < len(utiles):
        return _r("attente", "Fais l'essai Turbo jusqu'au bout : MapGab réglera ensuite les ailettes du turbo tout seul, si besoin.")
    haut = [x for x in ok if x["valeur"] > CALME or x["mes_max"] > turbo_max]
    bas = [x for x in ok if x["valeur"] < -CALME]
    if not haut and not bas:
        return _r("bon", "Ailettes du turbo : bien réglées, rien à changer.")
    if banc_pts:
        n = sorted(banc_pts, key=lambda p: p["regime"])
        e = [abs(x["cons"] - np.interp((x["de"] + x["a"]) / 2, [p["regime"] for p in n], [p["turbo_consigne_mbar"] for p in n])) for x in ok]
        if np.median(e) > 250:
            return _r("doute", "Ailettes : la pression demandée par la voiture n'est pas celle de la carto ouverte. Ouvre la carto qui est "
                               "vraiment dans la voiture.")
    if any(x["valeur"] < -PANNE for x in ok):
        return _r("doute", "Ailettes : il manque trop de pression pour que ce soit un réglage. Cherche d'abord une fuite de durite, une "
                           "dépression ou des ailettes grippées, puis refais l'essai.")
    if org["etat"] in ("origine", "proche"):
        return _r("doute", "Ailettes : l'écart existe déjà avec les réglages d'origine, c'est donc plutôt une panne (durite, dépression, ailettes "
                           "grippées). MapGab n'y touche pas.")
    l = reconnaitre(data, cartes)
    if not l:
        return _r("doute", "Ailettes : je ne reconnais pas ces cartes avec certitude sur ce calculateur, je n'y touche pas. "
                  + ("Baisse plutôt un peu la pression demandée." if haut else "Baisse un peu la pression demandée, ou contrôle les durites."))
    zones = []
    for x in ok:
        v = x["valeur"]
        p = -min(MOINS, v / 75) if v > CALME else min(PLUS, -v / 100) if v < -CALME else 0.0
        if x["mes_max"] > turbo_max:
            p = min(p, -1.0)
        elif p > 0 and (turbo_max - x["mes_max"] < 60 or org["origine"] is None):
            p = 0.0                                       # déjà au bord de la limite, ou pas d'origine pour borner la hausse
        zones.append({"regime": (x["de"] + x["a"]) / 2, "points": round(p, 1), "ecart": round(v)})
    if not any(z["points"] for z in zones):
        return _r("doute", "Ailettes : le turbo est à sa limite" + ("" if org["origine"] is not None else ", ou je n'ai pas la carto d'origine pour "
                  "monter sans risque") + ". Mieux vaut baisser un peu la pression demandée.")
    neuf = calculer(data, l, zones, org["origine"])
    if not neuf:
        return _r("doute", "Ailettes : déjà au maximum raisonnable. Le turbo est à sa limite : baisse un peu la pression demandée.")
    a, b = min(z["points"] for z in zones), max(z["points"] for z in zones)
    f = lambda p: f"{abs(p):.1f}".replace(".", ",").replace(",0", "")
    quoi = " et ".join(t for t in ((f"les fermer un peu (+{f(b)} points au plus) là où la pression manque" if b > 0 else ""),
                                   (f"les ouvrir un peu (−{f(a)} points au plus) là où elle dépasse" if a < 0 else "")) if t)
    return _r("pret", f"Ailettes du turbo : MapGab peut {quoi}. Tes autres réglages ne bougent pas.", zones)


def calculer(data, cartes, zones, origine=None):
    """[(carte, nouvelles valeurs)] pour les cartes qui changent vraiment."""
    data = bytes(data)
    r, p = np.array([z["regime"] for z in zones], float), np.array([z["points"] for z in zones], float)
    out = []
    for c in cartes:
        a = np.asarray(c.lire(data)).astype(float)
        o = np.asarray(c.lire(origine)).astype(float) if origine is not None else a
        x, y = np.array(c.axe_x, float), np.array(c.axe_y, float)
        gx = np.interp(x, r, p) * np.interp(x, [1750, 2000], [0, 1])
        gy = np.interp(y, [y[-1] * 0.45, y[-1] * 0.65], [0, 1])                # forte charge seulement
        m = a + np.outer(gy, gx) / POINT
        plafond = np.minimum(np.maximum(o + TOTAL_PLUS / POINT, a), max(o.max(), a.max()))
        m = np.clip(m, np.minimum(o - TOTAL_MOINS / POINT, a), plafond)
        m = np.rint(m)
        if np.abs(m - a).max() >= 0.3 / POINT:
            out.append((c, m))
    return out


def appliquer(travail, base, cartes, zones, origine=None):
    """Écrit la correction dans travail, calculée depuis la carto essayée (base) : deux clics ne s'empilent pas."""
    journal = []
    for c, m in calculer(base, reconnaitre(base, cartes), zones, origine):
        a = np.asarray(c.lire(bytes(base))).astype(float)
        travail[c.data_offset:c.fin] = c.encoder(m)
        journal.append({"carte": c.nom, "role": "Ailettes du turbo", "max_avant": int(a.max()), "max_apres": int(m.max()),
                        "cellules_changees": int((m != a).sum()), "source": "ailettes (essai turbo)"})
    return journal
