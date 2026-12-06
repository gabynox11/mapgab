"""Expertise d'une carto : intégrité, comparaison avec l'origine et la version précédente du même logiciel,
changements carte par carte (par régime), points de vigilance croisés avec le profil moteur et les logs réels.
Lecture seule : rien n'est modifié."""
import json
import re
from pathlib import Path

import numpy as np

from . import profils as P

ECHELLE_ROLE = {"demande_conducteur": ("couple", "Nm"), "limiteur_couple": ("couple", "Nm"),
                "couple_vers_quantite": ("quantite", "mg"), "limiteur_fumee": ("lambda", "λ"),
                "consigne_turbo": ("turbo", "mbar"), "turbo_max": ("turbo", "mbar"),
                "consigne_rail": ("rail", "bar"), "duree_injection": ("duree", "µs"),
                "consigne_ralenti": ("turbo", "tr/min"), "consigne_air_egr": ("air", "mg/coup"),
                "linearisation_capteur": ("turbo", "brut")}
MARQUES_MODIF = re.compile(r"stage|mod|_chk|cs_ok|mapgab|tun|eco|perf|davinci|egr|dpf|fap|sans_checksum|nochk", re.I)


# ---------- limites effectives ----------
def effectif(moteur):
    """Limites matérielles du profil + la tolérance choisie (0 à 10 %) : turbo, rail, embrayage.
    Lambda (fumée) et EGT (fonte des pistons, sans signe avant-coureur) restent des seuils fermes."""
    m = dict(moteur)
    t = max(0.0, min(10.0, float(m.get("depassement_limites_pct") or 0))) / 100
    for k, d in (("turbo_max_mbar", 2600), ("rail_max_bar", 1600), ("limite_embrayage_nm", None)):
        if m.get(k) or d:
            m[k] = int(round((m.get(k) or d) * (1 + t)))
    m["_tolerance"] = round(t * 100)
    m["_base"] = {k: moteur.get(k) for k in ("turbo_max_mbar", "rail_max_bar", "limite_embrayage_nm")}
    return m


# ---------- 1) intégrité ----------
def integrite(data, ref=None):
    pb = []
    n = len(data)
    if n & (n - 1):
        pb.append(f"taille {n} octets : pas une taille de mémoire (128 Ko, 256 Ko, 512 Ko, 1 Mo, 2 Mo…)")
    if ref is not None and len(ref) != n:
        pb.append(f"taille différente de l'origine ({n} au lieu de {len(ref)} octets)")
    rempl = data.count(b"\xef\xbf\xbd")
    if rempl > 50:
        pb.append(f"{rempl} séquences « � » : le fichier a été converti en texte pendant un transfert, il est détruit")
    if n and data.count(0xFF) / n > 0.97:
        pb.append("presque entièrement vide (FF) : lecture ratée ?")
    sw = P.numero_logiciel(data)
    if ref is not None and sw and P.numero_logiciel(ref) and sw != P.numero_logiciel(ref):
        pb.append(f"logiciel {sw} différent de l'origine ({P.numero_logiciel(ref)})")
    return {"ok": not pb, "problemes": pb, "taille": n, "logiciel": sw}


# ---------- 2) retrouver l'origine et la version précédente ----------
def _meme_logiciel(p, sw, taille):
    try:
        if p.stat().st_size != taille:
            return False
        d = p.read_bytes()
        return (P.numero_logiciel(d) or P.cle_fichier(d)) == sw
    except OSError:
        return False


def retrouver(chemin, data, sw, origine_dir, modif_dir):
    """Origine : même logiciel dans « origine » (nom sans marque de modif de préférence).
    Précédente : la « source » notée dans le journal de MapGab, sinon la modif du même logiciel juste avant."""
    taille, chemin = len(data), Path(chemin) if chemin else None
    ori = [p for p in Path(origine_dir).glob("*") if p.is_file() and _meme_logiciel(p, sw, taille)]
    ori.sort(key=lambda p: (bool(MARQUES_MODIF.search(p.name)), p.stat().st_mtime))
    prec = None
    if chemin:
        for j in (chemin.with_name(chemin.name + ".journal.json"),
                  chemin.with_name(re.sub(r"_chk_ok(?=\.)", "", chemin.name, flags=re.I) + ".journal.json")):
            try:
                src = json.loads(j.read_text(encoding="utf-8")).get("source")
            except (OSError, ValueError):
                continue
            for d in (modif_dir, origine_dir):
                if src and (Path(d) / src).exists():
                    prec = Path(d) / src
                    break
            if prec:
                break
    if prec is None:
        mods = [p for p in Path(modif_dir).glob("*") if p.is_file() and p.suffix.lower() not in (".json", ".csv")
                and (not chemin or p.resolve() != chemin.resolve()) and _meme_logiciel(p, sw, taille)
                and (not chemin or not chemin.exists() or p.stat().st_mtime < chemin.stat().st_mtime)
                and not (chemin and re.sub(r"_chk_ok", "", chemin.stem, flags=re.I) == p.stem)]
        prec = max(mods, key=lambda p: p.stat().st_mtime) if mods else None
    return (ori[0] if ori else None), prec


# ---------- 3) comparaison carte par carte ----------
def _zones(a, b):
    if a is None or len(a) != len(b):
        return []
    d = np.frombuffer(a, np.uint8) != np.frombuffer(b, np.uint8)
    idx = np.flatnonzero(d)
    if not len(idx):
        return []
    coupe = np.flatnonzero(np.diff(idx) > 16)
    debuts = np.r_[idx[0], idx[coupe + 1]]
    fins = np.r_[idx[coupe], idx[-1]] + 1
    return list(zip(debuts.tolist(), fins.tolist()))


def _carte(cartes, off):
    return next((c for c in cartes if c.offset == off), None) or \
        next((c for c in cartes if c.data_offset <= off < c.fin), None)


def _profil_xy(c, data, f, role):
    """Résumé par colonne (axe X, en général le régime) : max, sauf fumée = lambda mini."""
    m = c.lire(data).astype(float) * f
    return (m.min(axis=0) if role == "limiteur_fumee" else m.max(axis=0)), m


def comparer(data, ori, prec, cartes, profil):
    lignes, vues = [], set()
    for role, (lib, _, _) in P.ROLES.items():
        ech, unite = ECHELLE_ROLE.get(role, ("turbo", "brut"))
        f = P.ECHELLES[ech]
        for off in P.adresses(profil, role):
            c = _carte(cartes, off)
            if c is None or c.offset in vues:
                continue
            vues.add(c.offset)
            n, mn = _profil_xy(c, data, f, role)
            o, mo = _profil_xy(c, ori, f, role) if ori is not None else (None, None)
            p, mp = _profil_xy(c, prec, f, role) if prec is not None else (None, None)
            ch_p = int((mp != mn).sum()) if mp is not None else None
            ch_o = int((mo != mn).sum()) if mo is not None else None
            if not ch_o and not ch_p:
                continue
            dec = 3 if role == "limiteur_fumee" else 0
            alt = False
            if role == "turbo_max" and mo is not None and c.ny > 1:
                lignes_bas = [i for i, y in enumerate(c.axe_y) if y < 900]   # axe Y = pression atmosphérique
                alt = bool(lignes_bas) and bool((mn[lignes_bas, :] > mo[lignes_bas, :]).any())
            lignes.append({
                "role": role, "carte": lib, "adresse": hex(c.offset), "unite": unite, "axe_x": list(c.axe_x),
                "origine": None if o is None else np.round(o, dec).tolist(),
                "precedente": None if p is None else np.round(p, dec).tolist(),
                "nouvelle": np.round(n, dec).tolist(),
                "cellules_vs_precedente": ch_p, "cellules_vs_origine": ch_o, "alt_relevee": alt,
                "extreme": {"origine": None if mo is None else round(float(mo.min() if dec else mo.max()), dec),
                            "precedente": None if mp is None else round(float(mp.min() if dec else mp.max()), dec),
                            "nouvelle": round(float(mn.min() if dec else mn.max()), dec)}})
    # zones modifiées hors des cartes du profil
    autres = []
    for a, b in _zones(prec if prec is not None else ori, data):
        c = _carte(cartes, a)
        if c is not None and c.offset in vues:
            continue
        cs = b - a <= 8 and a >= len(data) - 0x10000           # quelques octets en fin de flash : checksum
        autres.append({"adresse": hex(a), "octets": b - a,
                       "carte": "checksum (probable)" if cs and c is None else (c.nom or hex(c.offset)) if c else None})
    return lignes, autres


# ---------- 3 bis) cohérence des modifications (idées reprises de la méthode « verify_edit », réécrites) ----------
def coherence(data, ref, cartes, profil, lignes):
    """Erreurs invisibles carte par carte :
    1. copie parallèle oubliée : une carte non modifiée qui était quasi identique à une carte modifiée ;
    2. consigne turbo montée au-dessus du plafond turbo maxi (le calculateur prend le minimum : gain perdu) ;
    3. carte aplatie (devenue constante) ou saturée (valeur maxi brute) par la modification."""
    pts = []
    if ref is None:
        return pts
    zones = _zones(ref, data)
    if not zones:
        return pts

    def touchee(c):
        return any(a < c.fin and b > c.data_offset for a, b in zones)

    modif, intactes = [], []
    for c in cartes:
        if c.nx * c.ny < 6:
            continue
        (modif if touchee(c) else intactes).append(c)
    # 1) copies parallèles oubliées
    par_forme = {}
    for c in intactes:
        par_forme.setdefault((c.nx, c.ny), []).append(c)
    vues = set()
    for c in modif:
        r = c.lire(ref).astype(float).ravel()
        if np.ptp(r) == 0:
            continue
        for d in par_forme.get((c.nx, c.ny), []):
            if d.offset in vues:
                continue
            v = d.lire(ref).astype(float).ravel()
            ecart = np.abs(v - r).sum() / (np.abs(r).sum() + 1e-9)
            if ecart < 0.02 and list(d.axe_x) == list(c.axe_x):
                vues.add(d.offset)
                pts.append({"niveau": "attention",
                            "texte": f"Copie parallèle oubliée : {d.nom or hex(d.offset)} était identique à "
                                     f"{c.nom or hex(c.offset)} (modifiée) mais n'a pas été changée. Le calculateur "
                                     "peut basculer sur la copie (autre mode, régénération, rapport) et perdre le gain."})
    # 2) consigne turbo plafonnée par le turbo maxi
    ct = next((l for l in lignes if l["role"] == "consigne_turbo"), None)
    tm = next((l for l in lignes if l["role"] == "turbo_max"), None)
    if ct is None:
        for off in P.adresses(profil, "consigne_turbo"):
            c = _carte(cartes, off)
            if c is not None:
                ct = {"extreme": {"nouvelle": float(c.lire(data).max())}}
    if tm is None:
        for off in P.adresses(profil, "turbo_max"):
            c = _carte(cartes, off)
            if c is not None:
                m = c.lire(data).astype(float)
                i = int(np.argmin([abs(y - 1013) for y in c.axe_y])) if c.ny > 1 else 0
                tm = {"niveau_mer": float(m[i, :].max())}
    else:
        tm = None
        for off in P.adresses(profil, "turbo_max"):
            c = _carte(cartes, off)
            if c is not None:
                m = c.lire(data).astype(float)
                i = int(np.argmin([abs(y - 1013) for y in c.axe_y])) if c.ny > 1 else 0
                tm = {"niveau_mer": float(m[i, :].max())}
    if ct and tm and ct["extreme"]["nouvelle"] > tm["niveau_mer"]:
        pts.append({"niveau": "attention",
                    "texte": f"Consigne turbo {ct['extreme']['nouvelle']:.0f} mbar au-dessus du plafond turbo maxi "
                             f"({tm['niveau_mer']:.0f} mbar au niveau de la mer) : le calculateur garde le plus petit, "
                             "la consigne au-dessus ne sert à rien."})
    # 3) cartes aplaties ou saturées
    for c in modif:
        a, n = c.lire(ref), c.lire(data)
        if np.ptp(n) == 0 and np.ptp(a) > 0:
            pts.append({"niveau": "info", "texte": f"Carte {c.nom or hex(c.offset)} aplatie (valeur unique "
                                                   f"{int(n.flat[0])}) : voulu ?"})
        brut_max = 0xFFFF if n.dtype.itemsize == 2 else 0xFF
        if (n == brut_max).sum() > (a == brut_max).sum():
            pts.append({"niveau": "attention", "texte": f"Carte {c.nom or hex(c.offset)} saturée à la valeur brute "
                                                        "maxi : souvent un outil qui a « désactivé » une protection."})
    return pts


# ---------- 4) logs réels ----------
def depassement_turbo(logs, lire, chemin_log):
    """Dépassement mesuré − consigne, pied au plancher, dans le log récent le plus parlant : maximum global et
    maximum par tranche de 250 tr/min (pour corriger seulement là où ça dépasse)."""
    from . import limites as L
    for item in logs[:15]:
        try:
            log = lire(chemin_log(item["nom"]))
        except Exception:  # noqa
            continue
        if len(log.get("colonnes", [])) < 3:
            continue
        tc, tm = L._col(log, "turbo_cons"), L._col(log, "turbo_mes", exclure=("consigne", "demandée"))
        r = L._col(log, "regime")
        if tc is None or tm is None or r is None:
            continue
        ped = L._col(log, "pedale")
        if ped is None:              # sans pédale, impossible de savoir si c'était en charge (un log à vide trompe)
            continue
        charge = ped >= (80 if np.nanmax(ped) > 1.5 else 0.8)
        m = charge & (r > 1500) & (r < 4500) & np.isfinite(tm - tc)
        if m.sum() < 15:             # au moins une vraie accélération pied au plancher
            continue
        e, rr = (tm - tc)[m], r[m]
        i = int(np.nanargmax(e))
        tranches = {}
        for x, y in zip(rr, e):
            k = int(round(x / 250.0) * 250)
            tranches[k] = max(tranches.get(k, -1e9), float(y))
        return {"log": item["nom"], "ecart_max_mbar": int(e[i]), "regime": int(rr[i]),
                "ecart_moyen_mbar": int(np.nanmean(e)), "par_regime": {k: int(v) for k, v in sorted(tranches.items())}}
    return None


def _ecart_a(depass, rpm):
    """Dépassement mesuré le plus proche de ce régime (± 250 tr/min), sinon 0."""
    if not depass or not depass.get("par_regime"):
        return 0
    k = min(depass["par_regime"], key=lambda x: abs(x - rpm))
    return max(0, depass["par_regime"][k]) if abs(k - rpm) <= 250 else 0


# ---------- 5) points de vigilance ----------
def vigilance(lignes, moteur, profil, depass, autres, chk):
    pts = []

    def ajoute(niveau, texte):
        pts.append({"niveau": niveau, "texte": texte})

    L = {l["role"]: l for l in lignes}
    ct = L.get("consigne_turbo")
    lim_turbo = moteur.get("turbo_max_mbar") or 2600
    if ct:
        cmax = ct["extreme"]["nouvelle"]
        pics = [(v + _ecart_a(depass, x), x) for v, x in zip(ct["nouvelle"], ct["axe_x"])]
        pic, rpm_pic = max(pics) if pics else (cmax, 0)
        if depass and depass["ecart_max_mbar"] > 100 and pic > cmax:
            ajoute("danger" if pic > lim_turbo + 200 else "attention",
                   f"Turbo : consigne max {cmax:.0f} mbar, et le log « {depass['log']} » montre déjà "
                   f"jusqu'à +{depass['ecart_max_mbar']} mbar au-dessus de la consigne : pic réel possible ≈ {pic:.0f} mbar "
                   f"vers {rpm_pic} tr/min (limite {lim_turbo} mbar, tolérance {moteur.get('_tolerance', 0)} % comprise). Log pleine charge avant d'écrire.")
        elif cmax > lim_turbo:
            ajoute("attention", f"Turbo : consigne max {cmax:.0f} mbar au-dessus de la limite du profil ({lim_turbo}).")
        elif not depass:
            ajoute("info", "Turbo : aucun log avec consigne et pression mesurée pour vérifier le dépassement réel.")
    tm = L.get("turbo_max")
    if tm and tm.get("alt_relevee"):
            ajoute("attention", "Turbo maxi relevé aussi à basse pression atmosphérique (altitude) : l'origine y "
                                "protégeait le turbo de la survitesse.")
    fu = L.get("limiteur_fumee")
    lam_min = moteur.get("lambda_mini") or 1.05
    if fu:
        n, p, o = fu["extreme"]["nouvelle"], fu["extreme"]["precedente"], fu["extreme"]["origine"]
        haut = fu["nouvelle"][len(fu["nouvelle"]) // 2:]
        ref = fu["precedente"] or fu["origine"]
        if ref and any(a < b - 0.02 for a, b in zip(haut, ref[len(ref) // 2:])):
            ajoute("attention", f"Fumée : lambda mini abaissé dans les hauts régimes (jusqu'à {min(haut):.2f}) : "
                                "plus de fumée à prévoir.")
        if n < lam_min - 0.001 and (p is None or n < p) and (o is None or n < o):
            ajoute("attention", f"Fumée : lambda mini {n:.2f} sous le plancher du profil ({lam_min}).")
    lc = L.get("limiteur_couple")
    emb = moteur.get("limite_embrayage_nm")
    if lc and emb:
        cm = lc["extreme"]["nouvelle"]
        if cm >= emb - 1:
            ajoute("attention", f"Couple : limiteur à {cm:.0f} Nm = limite d'embrayage ({emb} Nm, tolérance comprise). "
                                "Embrayage d'origine : risque de patinage.")
        co = lc["extreme"]["origine"]
        if co:
            ajoute("info", f"Couple maxi : {co:.0f} → {cm:.0f} Nm ({(cm / co - 1) * 100:+.0f} % vs origine).")
    cr = L.get("consigne_rail")
    if cr and cr["extreme"]["nouvelle"] > (moteur.get("rail_max_bar") or 1600):
        ajoute("danger", f"Rail : consigne {cr['extreme']['nouvelle']:.0f} bar au-dessus du maxi du profil "
                         f"({moteur.get('rail_max_bar')} bar).")
    for adr, txt in (profil.get("interdites") or {}).items():
        a = int(adr, 16)
        if any(int(z["adresse"], 16) <= a < int(z["adresse"], 16) + z["octets"] + 512 for z in autres):
            ajoute("danger", f"Carte protégée {adr} touchée : {txt}")
    vraies = [z for z in autres if z["carte"] != "checksum (probable)"]
    if vraies:
        ajoute("info", f"{len(vraies)} autre(s) zone(s) modifiée(s) hors des cartes du profil "
                       f"({sum(z['octets'] for z in vraies)} octets) : voir la liste.")
    ajoute("ok" if chk == "recalculé" else "attention" if chk == "absent" else "info", {
        "recalculé": "Checksum : recalculé (le fichier « chk_ok » ne diffère de sa version sans checksum que par la zone de checksum).",
        "absent": "Checksum : pas recalculé (fichier sans checksum) : à corriger avant d'écrire.",
        "inconnu": "Checksum : impossible à vérifier ici (MapGab ne le calcule pas) : contrôle-le dans ton outil.",
        "modifie": "Checksum : la copie de travail a été modifiée : après « Enregistrer », corrige le checksum."}[chk])
    return pts


def etat_checksum(chemin, data):
    if not chemin:
        return "inconnu"
    p = Path(chemin)
    if re.search(r"sans_checksum|nochk|_noCHK", p.name, re.I) and not re.search(r"chk_ok|cs_ok", p.stem[-12:], re.I):
        return "absent"
    sans = p.with_name(re.sub(r"_chk_ok(?=\.)", "", p.name, flags=re.I))
    if sans != p and sans.exists():
        z = _zones(sans.read_bytes(), data)
        if z and sum(b - a for a, b in z) <= 64:
            return "recalculé"
    return "inconnu"


def expertiser(data, chemin, profil, cartes, sw, origine_dir, modif_dir, logs=None, lire_log=None, chemin_log=None,
               modifie=False):
    ori_p, prec_p = retrouver(chemin, data, sw, origine_dir, modif_dir)
    ori = ori_p.read_bytes() if ori_p else None
    prec = prec_p.read_bytes() if prec_p else None
    integ = integrite(data, ori)
    if not integ["ok"] and any("détruit" in x or "taille" in x for x in integ["problemes"]):
        return {"integrite": integ, "verdict": "NE PAS ÉCRIRE : fichier abîmé", "niveau": "danger",
                "origine": ori_p.name if ori_p else None, "precedente": prec_p.name if prec_p else None,
                "cartes": [], "autres_zones": [], "vigilance": []}
    lignes, autres = comparer(data, ori, prec, cartes, profil)
    moteur = effectif({**P.MOTEUR_DEFAUT, **(profil.get("moteur") or {})})
    depass = depassement_turbo(logs or [], lire_log, chemin_log) if lire_log else None
    chk = "modifie" if modifie else etat_checksum(chemin, data)
    pts = vigilance(lignes, moteur, profil, depass, autres, chk)
    try:
        pts[-1:-1] = coherence(data, prec if prec is not None else ori, cartes, profil, lignes)
    except Exception as e:  # noqa — un contrôle en plus ne doit jamais casser l'expertise
        pts.append({"niveau": "info", "texte": f"Contrôle de cohérence indisponible : {e}"})
    if not integ["ok"]:
        pts.insert(0, {"niveau": "attention", "texte": "Intégrité : " + " ; ".join(integ["problemes"])})
    nd, na = sum(p["niveau"] == "danger" for p in pts), sum(p["niveau"] == "attention" for p in pts)
    if ori is None:
        pts.insert(0, {"niveau": "info", "texte": "Origine introuvable dans « fichiers\\origine » pour ce logiciel : "
                                                  "comparaison avec la version précédente seulement."})
    corr = corrections(data, ori, prec, cartes, profil, moteur, depass, pts)
    verdict = ("À NE PAS ÉCRIRE en l'état" if nd else
               f"Écrivable avec prudence : {na} point(s) à vérifier" if na else "Cohérent, rien d'anormal relevé")
    return {"integrite": integ, "origine": ori_p.name if ori_p else None, "precedente": prec_p.name if prec_p else None,
            "cartes": lignes, "autres_zones": autres[:30], "turbo_log": depass, "checksum": chk,
            "vigilance": pts, "verdict": verdict, "corrections": [{k: v for k, v in c_.items() if k != "_matrices"}
                                                                for c_ in corr], "niveau": "danger" if nd else "attention" if na else "ok"}


def corrections(data, ori, prec, cartes, profil, moteur, depass, pts):
    """Corrections proposées pour les seuls points « danger » : le minimum pour rentrer dans les clous
    (jamais sous l'origine, rien de touché ailleurs). Chaque correction porte les matrices brutes à écrire."""
    out = []
    lim_turbo = moteur.get("turbo_max_mbar") or 2600
    textes = " ".join(p["texte"] for p in pts if p["niveau"] == "danger")
    ref = ori if ori is not None else prec
    if "Turbo" in textes and depass:
        mats, faits = [], []
        for off in P.adresses(profil, "consigne_turbo"):
            c = _carte(cartes, off)
            if c is None:
                continue
            m = c.lire(data).astype(float)
            base = c.lire(ref).astype(float) if ref is not None else np.zeros_like(m)
            n = m.copy()
            for j, x in enumerate(c.axe_x):
                e = _ecart_a(depass, x)
                if e > 0:
                    plafond = lim_turbo + 200 - e           # pic réel attendu ≤ limite + 200 mbar
                    n[:, j] = np.maximum(np.minimum(m[:, j], plafond), base[:, j])
            if (n != m).any():
                mats.append((c, n))
                cols = [j for j in range(m.shape[1]) if (n[:, j] != m[:, j]).any()]
                faits.append(f"{hex(c.offset)}, {c.axe_x[cols[0]]}–{c.axe_x[cols[-1]]} tr/min : "
                             f"{int(m[:, cols].max())} → {int(n[:, cols].max())} mbar max")
        if mats:
            out.append({"id": "turbo", "titre": "Abaisser la consigne turbo là où le turbo dépasse",
                        "texte": "Plafonne la consigne pour que consigne + dépassement mesuré reste sous "
                                 f"{lim_turbo + 200} mbar, sans descendre sous l'origine. " + " ; ".join(faits),
                        "_matrices": mats})
    if "Rail" in textes:
        mats = []
        for off in P.adresses(profil, "consigne_rail"):
            c = _carte(cartes, off)
            if c is not None:
                m = c.lire(data).astype(float)
                n = np.minimum(m, (moteur.get("rail_max_bar") or 1600) / P.ECHELLES["rail"])
                if (n != m).any():
                    mats.append((c, n))
        if mats:
            out.append({"id": "rail", "titre": "Ramener le rail sous le maxi du profil",
                        "texte": f"Plafonne la consigne rail à {moteur.get('rail_max_bar') or 1600} bar.", "_matrices": mats})
    if "Carte protégée" in textes and ref is not None:
        mats = []
        for adr in (profil.get("interdites") or {}):
            c = _carte(cartes, int(adr, 16))
            if c is not None and c.lire(data).tobytes() != c.lire(ref).tobytes():
                mats.append((c, c.lire(ref).astype(float)))
        if mats:
            out.append({"id": "protegee", "titre": "Remettre les cartes protégées d'origine",
                        "texte": "Recopie la ou les cartes protégées depuis " + ("l'origine." if ori is not None
                                                                              else "la version précédente."),
                        "_matrices": mats})
    for c_ in out:
        c_["coche"] = True                       # bloquant : proposé coché
    att = " ".join(p["texte"] for p in pts if p["niveau"] == "attention")
    if "Fumée" in att and ref is not None:
        mats = []
        for off in P.adresses(profil, "limiteur_fumee"):
            c = _carte(cartes, off)
            if c is None:
                continue
            m = c.lire(data).astype(float)
            r_ = c.lire(prec if prec is not None else ref).astype(float)
            n = m.copy()
            h = m.shape[1] // 2
            n[:, h:] = np.maximum(m[:, h:], r_[:, h:])          # haut régime : lambda mini de la version d'avant
            if (n != m).any():
                mats.append((c, n))
        if mats:
            out.append({"id": "fumee", "titre": "Moins de fumée en haut",
                        "texte": "Remet le lambda mini de la version précédente dans la moitié haute des régimes "
                                 "(un peu moins de puissance en haut, nettement moins de fumée).", "_matrices": mats})
    if "altitude" in att and ori is not None:
        mats = []
        for off in P.adresses(profil, "turbo_max"):
            c = _carte(cartes, off)
            if c is None:
                continue
            m, o = c.lire(data).astype(float), c.lire(ori).astype(float)
            n = m.copy()
            for i, y in enumerate(c.axe_y if c.ny > 1 else []):
                if y < 900:                                  # axe Y = pression atmosphérique
                    n[i, :] = np.minimum(m[i, :], o[i, :])
            if (n != m).any():
                mats.append((c, n))
        if mats:
            out.append({"id": "altitude", "titre": "Protection turbo en altitude d'origine",
                        "texte": "Remet le turbo maxi d'origine sous 900 mbar de pression atmosphérique "
                                 "(rien ne change au niveau de la mer).", "_matrices": mats})
    emb = moteur.get("limite_embrayage_nm")
    if "embrayage" in att and emb:
        mats = []
        for off in P.adresses(profil, "limiteur_couple"):
            c = _carte(cartes, off)
            if c is not None:
                m = c.lire(data).astype(float)
                n = np.minimum(m, (emb - 20) / P.ECHELLES["couple"])
                if ori is not None:
                    n = np.maximum(n, c.lire(ori).astype(float))
                if (n != m).any():
                    mats.append((c, n))
        if mats:
            out.append({"id": "embrayage", "titre": f"Marge embrayage ({emb - 20} Nm)",
                        "texte": f"Plafonne le limiteur de couple à {emb - 20} Nm, 20 Nm sous la limite d'embrayage "
                                 "du profil (jamais sous l'origine).", "_matrices": mats})
    for c_ in out:
        c_.setdefault("coche", False)            # simple vigilance : proposé décoché, à toi de choisir
    corrections.derniere = out
    return out


corrections.derniere = []


# canal → (pourquoi il sert, indispensable pour pousser ?)
CANAUX_MAX = {
    "régime": ("base de tout", True), "pédale": ("repérer la pleine charge", True),
    "consigne turbo": ("comparer au turbo réel", True), "pression turbo mesurée": ("marge du turbo", True),
    "commande turbo": ("VNT en butée ou non : marge restante du turbo", False),
    "consigne rail": ("comparer au rail réel", False), "pression rail mesurée": ("marge de la pompe", False),
    "lambda": ("marge de fumée : sans lui, le carburant n'est pas poussé", False),
    "température gaz": ("EGT : sécurité pistons/turbo pour pousser le carburant", False),
    "quantité injectée": ("carburant réellement injecté", False), "masse d'air": ("air réel (si débitmètre)", False),
    "température air admission": ("air trop chaud = moins de marge", False),
    "pression atmosphérique": ("correction altitude", False), "vitesse véhicule": ("patinage d'embrayage", False)}
PLAN_LOG = {
    "canaux": list(CANAUX_MAX),
    "etapes": ["Moteur chaud (huile > 80 °C), route dégagée ou circuit.",
               "3e rapport, stabilise vers 1300 tr/min, puis pied au plancher jusqu'à 4500 tr/min.",
               "Relâche, laisse redescendre, et refais la même accélération une 2e fois.",
               "Si possible, une 3e en 4e rapport (charge plus longue, plus parlante pour le turbo).",
               "Arrête le log, puis « Pousser au maximum » (ou « Affiner ») : l'IA choisit, tu appliques, puis on recommence "
               "un log : chaque tour monte d'un cran tant que tout reste dans les limites du profil."]}


def affiner_par_log(data, ori, cartes, profil, moteur, log, pousser=False):
    moteur = moteur if "_tolerance" in moteur else effectif(moteur)
    """Corrections fines par régime d'après un log pleine charge : turbo qui dépasse ou qui ne suit pas,
    rail qui décroche, fumée (si lambda mesuré). Toujours le minimum, jamais sous l'origine."""
    from . import limites as L
    r = L._col(log, "regime")
    if r is None:
        return [], ["Le log n'a pas le régime moteur."]
    ped = L._col(log, "pedale")
    tc, tm = L._col(log, "turbo_cons"), L._col(log, "turbo_mes", exclure=("consigne", "demandée"))
    rc, rm = L._col(log, "rail_cons"), L._col(log, "rail_mes", exclure=("consigne", "demandée"))
    lam = L._col(log, "lambda")
    egt, vnt = L._col(log, "egt"), L._col(log, "vnt")
    if ped is not None:
        pp = ped >= (85 if np.nanmax(ped) > 1.5 else 0.85)
    elif tc is not None:
        pp = tc > np.nanpercentile(tc, 75)
    else:
        return [], ["Le log n'a ni pédale ni consigne turbo : impossible de trouver la pleine charge."]
    pp &= (r > 1300) & (r < 4800)
    if pp.sum() < 10:
        return [], ["Pas assez de points pied au plancher : refais deux accélérations à fond de 1300 à 4500 tr/min."]
    notes, out = [], []

    def par_tranche(v):
        t = {}
        for x, y in zip(r[pp], v[pp]):
            if np.isfinite(y):
                k = int(round(x / 250.0) * 250)
                t.setdefault(k, []).append(float(y))
        return {k: (max(vs), min(vs), float(np.mean(vs))) for k, vs in t.items() if len(vs) >= 2}

    def proche(t, x):
        if not t:
            return None
        k = min(t, key=lambda z: abs(z - x))
        return t[k] if abs(k - x) <= 250 else None

    lim_turbo = moteur.get("turbo_max_mbar") or 2600
    if tc is not None and tm is not None:
        ec = par_tranche(tm - tc)
        vt = par_tranche(vnt) if vnt is not None else None
        mats, faits, montes = [], [], []
        for off in P.adresses(profil, "consigne_turbo"):
            c = _carte(cartes, off)
            if c is None:
                continue
            m = c.lire(data).astype(float)
            o = c.lire(ori).astype(float) if ori is not None else np.zeros_like(m)
            n = m.copy()
            for j, x in enumerate(c.axe_x):
                e = proche(ec, x)
                if not e:
                    continue
                emax, emin, _ = e
                if emax > 150:                        # dépasse : on retire le dépassement (moins 100 de marge)
                    n[:, j] = np.maximum(m[:, j] - (emax - 100), o[:, j])
                elif emin < -200 and x > 2000:        # ne suit pas : consigne inutile qui ouvre la porte à la fumée
                    n[:, j] = np.maximum(np.minimum(m[:, j], m[:, j].max() + emin + 100), o[:, j])
                elif pousser and emax < 80 and emin > -120 and m[:, j].max() < lim_turbo:
                    v = proche(vt, x) if vt else None
                    if v is None or v[0] < 85:            # VNT pas en butée (ou inconnue) : un cran de +80 mbar
                        haut = m[:, j] >= 0.85 * m[:, j].max()   # seulement la zone pleine charge
                        # au-delà de la limite de base (zone de tolérance) : seulement si la VNT est mesurée,
                        # loin de la butée, et que le turbo suit à 50 mbar près
                        base_t = (moteur.get("_base") or {}).get("turbo_max_mbar") or lim_turbo
                        sur = v is not None and v[0] < 80 and emax < 50 and emin > -80
                        n[haut, j] = np.minimum(m[haut, j] + 80, lim_turbo if sur else max(base_t, m[:, j].max()))
                        if (n[:, j] != m[:, j]).any():
                            montes.append(x)
            n = np.minimum(n, np.maximum(lim_turbo, o))
            if (n != m).any():
                mats.append((c, n))
                cols = [j for j in range(m.shape[1]) if (n[:, j] != m[:, j]).any()]
                faits.append(", ".join(f"{c.axe_x[j]} tr/min {int(m[:, j].max())}→{int(n[:, j].max())}" for j in cols))
        if mats:
            out.append({"id": "log_turbo", "titre": "Caler la consigne turbo sur le turbo réel"
                        + (f" (+80 mbar là où il a de la marge : {', '.join(map(str, montes))} tr/min)" if montes else ""),
                        "texte": "D'après le log : " + " ; ".join(faits) + " mbar.", "_matrices": mats, "coche": True})
        else:
            notes.append("Turbo : la pression mesurée suit bien la consigne, rien à corriger.")
    else:
        notes.append("Turbo : il manque la consigne ou la pression mesurée dans le log.")
    if rc is not None and rm is not None:
        er = par_tranche(rm - rc)
        bas = [k for k, (_, emin, _) in er.items() if emin < -100]
        notes.append(f"Rail : décroche de plus de 100 bar vers {', '.join(map(str, sorted(bas)))} tr/min "
                     "(pompe ou régulateur à la limite : ne monte pas la consigne rail)." if bas else
                     "Rail : la pression suit la consigne.")
    if lam is not None:
        lm = par_tranche(lam)
        lmin = moteur.get("lambda_mini") or 1.05
        trop = [k for k, (_, mn, _) in lm.items() if mn < lmin]
        if trop:
            mats = []
            for off in P.adresses(profil, "limiteur_fumee"):
                c = _carte(cartes, off)
                if c is None:
                    continue
                m = c.lire(data).astype(float)
                n = m.copy()
                for j, x in enumerate(c.axe_x):
                    if any(abs(k - x) <= 250 for k in trop):
                        n[:, j] = np.maximum(m[:, j], (lmin + 0.02) / P.ECHELLES["lambda"])
                if (n != m).any():
                    mats.append((c, n))
            if mats:
                out.append({"id": "log_fumee", "titre": "Remonter le lambda mini là où ça fume",
                            "texte": f"Lambda mesuré sous {lmin} vers {', '.join(map(str, sorted(trop)))} tr/min : "
                                     f"limiteur de fumée remonté à {lmin + 0.02:.2f} sur ces régimes.",
                            "_matrices": mats, "coche": True})
    if pousser:
        _pousser(data, ori, cartes, profil, moteur, r, pp, rc, rm, lam, egt, par_tranche, proche, out, notes)
    corrections.derniere = out
    return out, notes


def _pousser(data, ori, cartes, profil, moteur, r, pp, rc, rm, lam, egt, par_tranche, proche, out, notes):
    """Un cran de plus là où le log montre de la marge, sans jamais dépasser les limites du profil moteur."""
    # rail : +3 % en pleine charge là où la pompe suit, plafonné au maxi du profil
    if rc is not None and rm is not None:
        er, rmax = par_tranche(rm - rc), (moteur.get("rail_max_bar") or 1600) / P.ECHELLES["rail"]
        mats, regs = [], []
        for off in P.adresses(profil, "consigne_rail"):
            c = _carte(cartes, off)
            if c is None:
                continue
            m = c.lire(data).astype(float)
            n = m.copy()
            for j, x in enumerate(c.axe_x):
                e = proche(er, x)                         # axe X = régime (Rail_pSetPointBase)
                if e and e[1] > -50 and m[:, j].max() < rmax:
                    haut = m[:, j] >= 0.85 * m[:, j].max()
                    base_r = ((moteur.get("_base") or {}).get("rail_max_bar") or 1600) / P.ECHELLES["rail"]
                    plaf = rmax if e[1] > -20 else max(base_r, m[:, j].max())   # tolérance : rail parfait seulement
                    n[haut, j] = np.minimum(m[haut, j] * 1.03, plaf)
                    if (n[:, j] != m[:, j]).any():
                        regs.append(x)
            if (n != m).any():
                mats.append((c, n))
        if mats:
            out.append({"id": "max_rail", "titre": "Rail +3 % là où la pompe suit",
                        "texte": f"Pleine charge, plafonné à {moteur.get('rail_max_bar') or 1600} bar.", "_matrices": mats})
    else:
        notes.append("Rail : pas poussé (consigne et pression mesurée absentes du log).")
    # carburant : seulement si la fumée (lambda) est mesurée, et l'EGT si on l'a
    lmin, egt_max = moteur.get("lambda_mini") or 1.05, moteur.get("egt_max_c") or 780
    if lam is None:
        notes.append("Carburant : pas poussé, il faut la lambda dans le log (sinon impossible de savoir s'il reste "
                     "de la marge avant la fumée).")
    else:
        lm = par_tranche(lam)
        et = par_tranche(egt) if egt is not None else {}
        seuil = 0.08 if egt is not None else 0.12        # sans EGT : marge plus large
        marge = [k for k, (_, mn, _) in lm.items() if mn > lmin + seuil and
                 (not et or (proche(et, k) or (0,))[0] < egt_max - 60)]
        if marge:
            mats = []
            for off in P.adresses(profil, "limiteur_fumee"):
                c = _carte(cartes, off)
                if c is None:
                    continue
                m = c.lire(data).astype(float)
                n = m.copy()
                for j, x in enumerate(c.axe_x):
                    if any(abs(k - x) <= 250 for k in marge):
                        n[:, j] = np.maximum(m[:, j] - 0.03 / P.ECHELLES["lambda"], lmin / P.ECHELLES["lambda"])
                if (n != m).any():
                    mats.append((c, n))
            if mats:
                out.append({"id": "max_carbu", "titre": "Un peu plus de carburant là où il reste de la marge",
                            "texte": f"Lambda mesuré > {lmin + seuil:.2f}" + (f" et EGT < {egt_max - 60} °C" if et else "")
                                     + f" vers {', '.join(map(str, sorted(marge)))} tr/min : limiteur de fumée −0,03 "
                                     f"(jamais sous {lmin}).", "_matrices": mats})
        if egt is None:
            notes.append("EGT absente : carburant poussé sur la seule lambda, avec une marge plus large.")
    # couple : limiteur vers la limite d'embrayage si turbo et fumée sont sains
    emb = moteur.get("limite_embrayage_nm")
    if emb and lam is not None and any(o_["id"] == "max_carbu" for o_ in out):
        mats = []
        for off in P.adresses(profil, "limiteur_couple"):
            c = _carte(cartes, off)
            if c is not None:
                m = c.lire(data).astype(float)
                n = np.minimum(m * 1.03, emb / P.ECHELLES["couple"])
                n = np.where(m >= 0.9 * m.max(), np.maximum(n, m), m)
                if (n != m).any():
                    mats.append((c, n))
        if mats:
            out.append({"id": "max_couple", "titre": f"Limiteur de couple +3 % (plafond embrayage {emb} Nm)",
                        "texte": "Seulement sur le plateau de couple, sans dépasser la limite d'embrayage du profil.",
                        "_matrices": mats})


def texte(r):
    """Résumé lisible (pour le Journal et pour l'IA)."""
    t = [f"Expertise : {r['verdict']}", f"Origine : {r.get('origine') or '—'} ; précédente : {r.get('precedente') or '—'}"]
    for l in r.get("cartes", []):
        e = l["extreme"]
        t.append(f"- {l['carte']} ({l['adresse']}) : {e['origine']} → {e['precedente']} → {e['nouvelle']} {l['unite']}"
                 f" ({l['cellules_vs_precedente'] if l['cellules_vs_precedente'] is not None else '?'} cellules vs précédente)")
    for p in r.get("vigilance", []):
        t.append(f"[{p['niveau']}] {p['texte']}")
    for c in r.get("corrections", []):
        t.append(f"Correction proposée « {c['id']} » : {c['titre']} — {c['texte']}")
    return "\n".join(t)
