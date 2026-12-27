"""« Tester ma carto » : logs courts pied au plancher, avec le moins de paramètres possible pour lire vite et juste.

Principe : le régime est découpé en tranches. Une tranche bien lue est gardée en mémoire (même après la fermeture de MapGab)
et n'est jamais redemandée ; après chaque accélération, MapGab dit seulement ce qu'il reste à refaire. L'enregistrement
démarre et s'arrête tout seul, à la pédale. Rien n'est écrit dans la voiture ni dans la carto."""
import datetime as dt
import json
import re
import threading
import time
from pathlib import Path

import numpy as np

from . import limites

DOSSIER = Path(__file__).resolve().parent.parent / "bibliotheque" / "essais"
TESTS = {
    "turbo": {"titre": "Turbo", "signaux": ["regime", "pedale", "turbo_cons", "turbo_mes"], "zone": (1500, 4500),
              "cons": "turbo_cons", "mes": "turbo_mes", "unite": "mbar", "plage": (600, 4500), "accord": 160, "calme": 0.8,
              "question": "le turbo suit-il ce que la carto lui demande ?"},
    "injection": {"titre": "Injection", "signaux": ["regime", "pedale", "rail_cons", "rail_mes"], "zone": (1500, 4500),
                  "cons": "rail_cons", "mes": "rail_mes", "unite": "bar", "plage": (100, 2600), "accord": 110, "calme": 0.4,
                  "question": "la pompe tient-elle la pression demandée ?"},
    "puissance": {"titre": "Puissance", "signaux": ["regime", "pedale"], "option": ["vitesse"], "zone": (2000, 4000),
                  "unite": "ch", "accord": 30, "question": "combien de chevaux en vrai, face au banc virtuel ?"},
}
ORDRE = ["turbo", "injection", "puissance"]
MINI = 2                       # mesures d'accord entre elles pour valider une tranche
SECURITE = "Circuit ou route fermée uniquement, moteur chaud. Ne regarde pas l'écran en roulant : MapGab parle."


# ---------- paramètres ----------
def choisir_canaux(test, canaux):
    """({signal: canal}, [signaux introuvables]) — le strict nécessaire, rien de plus."""
    T, pris, manque = TESTS[test], {}, []
    for s in T["signaux"] + T.get("option", []):
        c = None
        for mot in limites.CANAUX[s]:
            c = next((x for x in canaux if mot in x["nom"].lower() and x["id"] not in [p["id"] for p in pris.values()]
                      and not (s in ("turbo_mes", "rail_mes") and re.search(r"consigne|demand", x["nom"], re.I))
                      and not (s == "regime" and re.search(r"consigne|demand|ralenti|turbine", x["nom"], re.I))), None)
            if c:
                break
        if c:
            pris[s] = c
        elif s in T["signaux"]:
            manque.append(limites.CANAUX[s][0])
    return pris, manque


def _facteur(signal, unite):
    u = str(unite or "").lower().strip()
    if signal.startswith("turbo"):
        return {"bar": 1000.0, "kpa": 10.0, "hpa": 1.0}.get(u, 1.0)
    if signal.startswith("rail"):
        return {"kpa": 0.01, "mpa": 10.0, "mbar": 0.001}.get(u, 1.0)
    return 1.0


# ---------- mémoire ----------
def _fichier(cle, test):
    return DOSSIER / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', str(cle))}__{test}.json"


def charger(cle, test):
    try:
        m = json.loads(_fichier(cle, test).read_text(encoding="utf-8"))
        if isinstance(m.get("passages"), list):
            return m
    except (OSError, ValueError, AttributeError):
        pass
    return {"test": test, "passages": []}


def sauver(cle, test, m):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = _fichier(cle, test)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)                               # jamais de fichier à moitié écrit


def effacer(cle, test=None):
    for t in [test] if test else ORDRE:
        _fichier(cle, t).unlink(missing_ok=True)


def autres(sw, cle, test):
    """Mêmes essais faits avec d'autres cartos du même logiciel, pour comparer avant / après."""
    out = []
    for f in sorted(DOSSIER.glob(f"{sw}_*__{test}.json"), key=lambda p: p.stat().st_mtime, reverse=True) if DOSSIER.is_dir() else []:
        if f != _fichier(cle, test):
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
    return [m for m in out if m.get("passages")][:3]


# ---------- tri des mesures ----------
def trier(test, pts):
    """Mesures sûres d'un passage. Écartées : valeur absente ou impossible, régime qui ne monte pas, lecture figée, et la
    première seconde après l'appui (le turbo et la pompe montent encore)."""
    T, bons = TESTS[test], []
    if not pts:
        return []
    t0 = pts[0]["t"]
    for i, p in enumerate(pts):
        v = [p.get(s) for s in T["signaux"]]
        if any(not isinstance(x, (int, float)) or x != x for x in v) or not 600 <= p["regime"] <= 6000:
            continue
        if i and pts[i - 1].get("regime") and p["regime"] < pts[i - 1]["regime"] - 40:
            continue                                                    # patinage, changement de rapport, relâchement
        if "cons" in T:
            a, b = T["plage"]
            if not (a <= p[T["cons"]] <= b and a <= p[T["mes"]] <= b) or p["t"] - t0 < T["calme"]:
                continue
            fige = i >= 3 and p["regime"] - (pts[i - 3].get("regime") or 0) > 400 and \
                all(pts[i - k].get(T["mes"]) == p[T["mes"]] and pts[i - k].get(T["cons"]) == p[T["cons"]] for k in (1, 2, 3)) \
                and test == "turbo"
            if fige:
                continue
        bons.append(p)
    return bons


def _puissances(m, vehicule, rapport):
    from .diag.calculs import puissance_route
    out = []
    for k, p in enumerate(m["passages"]):
        q = p["points"]
        if len(q) < 6 or (q[-1]["t"] - q[0]["t"]) / (len(q) - 1) > 0.9:       # trop lent pour une accélération
            continue
        vit = all(isinstance(x.get("vitesse"), (int, float)) for x in q)
        L = {"colonnes": ["Temps (s)", "Régime moteur"] + (["Vitesse"] if vit else []),
             "donnees": [[x["t"] for x in q], [x["regime"] for x in q]] + ([[x["vitesse"] for x in q]] if vit else [])}
        try:
            r = puissance_route(L, vehicule, p.get("rapport") or rapport)
        except Exception:  # noqa — un passage inexploitable ne casse pas les autres
            continue
        out += [{"regime": x["regime"], "valeur": x["ch_moteur"], "passage": k} for x in r.get("points", [])]
    return out


def _groupe(valeurs, ecart):
    """Plus grand groupe de valeurs d'accord entre elles (à « ecart » près)."""
    v = sorted(valeurs)
    best = []
    for i in range(len(v)):
        g = [x for x in v[i:] if x - v[i] <= ecart]
        if len(g) > len(best):
            best = g
    return best


def tranches(test, m, vehicule="DIESEL", rapport=0):
    """État de chaque tranche de régime : ok (gardée), a_refaire (mal lue), manque (jamais mesurée)."""
    T, pas = TESTS[test], m.get("pas") or 500
    if test == "puissance":
        pts = _puissances(m, vehicule, rapport)
    else:
        pts = [{**p, "valeur": p[T["mes"]] - p[T["cons"]]} for q in m["passages"] for p in q["points"]]
    out = []
    for r in range(T["zone"][0], T["zone"][1], pas):
        q = [p for p in pts if r <= p["regime"] < r + pas]
        # sous 2000 tr/min le turbo est encore en train de monter : l'écart varie, et il n'est pas jugé
        g = _groupe([p["valeur"] for p in q], 600 if test == "turbo" and r < 2000 else T["accord"])
        ok = len(g) >= MINI and len(g) >= 0.6 * len(q)
        if test == "puissance":              # deux accélérations différentes : la pente et le vent faussent un passage seul
            ok = ok and len({p["passage"] for p in q if g[0] <= p["valeur"] <= g[-1]}) >= MINI
        x = {"de": r, "a": r + pas, "n": len(q), "etat": "ok" if ok else "a_refaire" if q else "manque"}
        if ok:
            bons = [p for p in q if g[0] <= p["valeur"] <= g[-1]]
            x["valeur"] = round(float(np.median(g)), 1)
            if test != "puissance":
                x["cons"] = round(float(np.median([p[T["cons"]] for p in bons])))
                x["mes"] = round(float(np.median([p[T["mes"]] for p in bons])))
                x["mes_max"] = round(float(max(p[T["mes"]] for p in bons)))
                x["pointe"] = round(float(max((p["valeur"] for p in q), key=abs)))
        out.append(x)
    return out


def consigne_conduite(tr):
    """Ce qu'il reste à faire, en une phrase ; '' si tout est bon."""
    reste = [x for x in tr if x["etat"] != "ok"]
    if not reste:
        return ""
    a, b = reste[0]["de"], reste[-1]["a"]
    depart = max(1200, a - 500)
    tout = len(reste) == len(tr)
    return (f"{'À faire' if tout else 'Il ne reste que'} {a} à {b} tr/min : en 3e (ou en 4e, plus de mesures), stabilise vers {depart} tr/min, puis pied "
            f"au plancher jusqu'à {b}. Relâche, c'est fini.")


# ---------- verdict ----------
def _plage(l):
    from .banc import _plages
    return _plages([x["de"] for x in l], l[0]["a"] - l[0]["de"]).replace(" tr/min", "") + " tr/min"


def verdict(test, tr, moteur, banc_pts=None):
    from .expertise import effectif
    from . import profils as P
    M = effectif({**P.MOTEUR_DEFAUT, **(moteur or {})})
    ok, ph, niveau = [x for x in tr if x["etat"] == "ok"], [], "vert"

    def dire(n, t):
        nonlocal niveau
        ph.append({"niveau": n, "texte": t})
        niveau = max(niveau, n, key=["vert", "orange", "rouge"].index)
    B = {p["regime"]: p for p in (banc_pts or [])}
    au = lambda r, cle: float(np.interp(r, sorted(B), [B[k][cle] for k in sorted(B)])) if B else None
    for x in ok:
        x["niveau"] = "vert"
    if not ok:
        return {"niveau": "gris", "phrases": [{"niveau": "gris", "texte": "Pas encore assez de mesures."}], "complet": False}
    if test == "turbo":
        haut = [x for x in ok if x["valeur"] > 100]
        fort = [x for x in haut if x["valeur"] > 150]
        bas = [x for x in ok if x["valeur"] < -120 and x["de"] >= 2000]
        mou = [x for x in bas if x["valeur"] < -200]
        lim = M["turbo_max_mbar"]
        trop = [x for x in ok if x["mes_max"] > lim]
        for l, n in ((haut, "orange"), (bas, "orange"), (fort, "rouge"), (mou, "rouge"), (trop, "rouge")):
            for x in l:
                x["niveau"] = n
        if haut:
            m = max(haut, key=lambda x: x["valeur"])
            dire("rouge" if fort else "orange", f"Le turbo dépasse la consigne de {m['valeur']:.0f} mbar vers {m['de']} tr/min "
                 f"({_plage(haut)}). Baisse la consigne turbo d'autant dans cette zone avant de pousser plus.")
        if bas:
            m = min(bas, key=lambda x: x["valeur"])
            dire("rouge" if mou else "orange", f"Le turbo n'atteint pas la consigne : {-m['valeur']:.0f} mbar de moins vers {m['de']} tr/min "
                 f"({_plage(bas)}). Il est à sa limite, ou il y a une fuite de durite : inutile d'en demander plus.")
        if trop:
            dire("rouge", f"Pression mesurée jusqu'à {max(x['mes_max'] for x in trop)} mbar, au-dessus de la limite de ton profil ({lim}).")
        iso = [x for x in ok if abs(x["pointe"]) > 250 and abs(x["pointe"] - x["valeur"]) > 160]
        if iso:
            dire("orange", f"Une pointe isolée de {iso[0]['pointe']:+d} mbar vue vers {iso[0]['de']} tr/min : à surveiller au prochain essai.")
        if not ph:
            dire("vert", "Le turbo suit bien la consigne sur toutes les tranches mesurées.")
    elif test == "injection":
        bas = [x for x in ok if x["valeur"] < -50]
        fort = [x for x in bas if x["valeur"] < -100]
        haut = [x for x in ok if x["valeur"] > 100]
        lim = M["rail_max_bar"]
        trop = [x for x in ok if x["mes_max"] > lim + 5]
        for l, n in ((bas, "orange"), (haut, "orange"), (fort, "rouge"), (trop, "rouge")):
            for x in l:
                x["niveau"] = n
        if bas:
            m = min(bas, key=lambda x: x["valeur"])
            dire("rouge" if fort else "orange", f"La pression de rampe décroche de {-m['valeur']:.0f} bar vers {m['de']} tr/min "
                 f"({_plage(bas)}) : pompe, filtre à gazole ou retours d'injecteurs à contrôler avant de pousser.")
        if haut:
            dire("orange", f"La pression de rampe dépasse la demande ({_plage(haut)}) : régulateur à surveiller.")
        if trop:
            dire("rouge", f"Pression de rampe jusqu'à {max(x['mes_max'] for x in trop)} bar, au-dessus de la limite du profil ({lim}).")
        if not ph:
            dire("vert", "La pompe tient la pression demandée sur toutes les tranches mesurées.")
    else:
        pic = max(ok, key=lambda x: x["valeur"])
        t = f"Environ {pic['valeur']:.0f} ch mesurés entre {pic['de']} et {pic['a']} tr/min"
        for x in ok:
            b = au((x["de"] + x["a"]) / 2, "puissance_reelle_ch")
            if b:
                x["banc"] = round(b)
                x["niveau"] = "orange" if not 0.82 * b <= x["valeur"] <= 1.25 * b else "vert"
        mou = [x for x in ok if x["niveau"] == "orange" and x["valeur"] < x["banc"]]
        trop = [x for x in ok if x["niveau"] == "orange" and x["valeur"] > x["banc"]]
        if pic.get("banc"):
            t += f" (banc virtuel : {pic['banc']} ch)"
        dire("orange" if mou or trop else "vert", t + ". Estimation : la pente, le vent et le poids comptent, compare surtout deux cartos au même endroit.")
        if trop:
            dire("orange", "Bien plus que le banc virtuel : résultat peu crédible. Vérifie le rapport choisi (3e ou 4e), ou la route descendait.")
        if mou:
            dire("orange", f"Moins que prévu : {_plage(mou)}. Regarde les essais turbo et injection.")
    if test == "turbo" and B:
        e = [abs(x["cons"] - au((x["de"] + x["a"]) / 2, "turbo_consigne_mbar")) for x in ok if x["de"] >= 2000]
        if len(e) >= 2 and np.median(e) > 250:
            dire("orange", f"La consigne lue s'écarte de {np.median(e):.0f} mbar de celle de la carto ouverte : est-ce bien elle qui est "
                 "dans la voiture ?")
    return {"niveau": niveau, "phrases": ph, "complet": len(ok) == len(tr)}


# ---------- déroulé en direct ----------
class Essai:
    """Reçoit les mesures une par une ; repère seul les accélérations, garde ce qui est bon, dit ce qu'il reste."""

    def __init__(self, test, canaux, cle, dire=lambda t: None, carto="", vehicule="DIESEL", rapport=0):
        self.test, self.canaux, self.cle, self.dire = test, canaux, cle, dire
        self.vehicule, self.rapport = vehicule, rapport
        self.m = charger(cle, test)
        self.m.update(carto=carto or self.m.get("carto", ""), rapport=rapport)
        self.cours, self.sans_progres, self.essais, self.etat = None, 0, 0, "attente"
        self.ped_max = 0.0
        self.message = consigne_conduite(self.tranches()) or "Tout est déjà mesuré."

    def tranches(self):
        return tranches(self.test, self.m, self.vehicule, self.rapport)

    def fini(self):
        return all(x["etat"] == "ok" for x in self.tranches())

    def ajouter(self, t, v):
        p = {"t": t}
        for s, c in self.canaux.items():
            x = v.get(c["id"])
            p[s] = x * _facteur(s, c.get("unite")) if isinstance(x, (int, float)) else None
        ped = p.get("pedale")
        if ped is None:
            if self.cours is not None:
                self.cours.append(p)
            return
        if self.canaux["pedale"].get("unite") != "%" and ped <= 1.5:
            ped *= 100
        self.ped_max = max(self.ped_max, ped)
        seuil = 88 if self.ped_max >= 95 or self.ped_max < 78 else 0.93 * self.ped_max     # certaines pédales plafonnent à 80 %
        if self.cours is None:
            if ped >= seuil:
                self.cours, self.etat = [p], "passage"
            return
        r0 = next((q["regime"] for q in reversed(self.cours) if q.get("regime")), None)
        if ped < seuil - 12 or (r0 and p.get("regime") and p["regime"] < r0 - 150):
            self.terminer()
        else:
            self.cours.append(p)

    def terminer(self):
        """Fin d'une accélération : tri, mise en mémoire, puis ce qu'il reste à faire."""
        pts, self.cours, self.etat = self.cours or [], None, "attente"
        etats = self.tranches()
        avant, places = [x["etat"] for x in etats], {x["de"]: x["n"] for x in etats if x["etat"] != "ok"}
        bons = trier(self.test, pts)
        if len(pts) >= 2:
            dtm = (pts[-1]["t"] - pts[0]["t"]) / (len(pts) - 1)
            if not self.m["passages"]:
                r = [q["regime"] for q in pts if q.get("regime")]
                self.m["pas"] = 250 if len(r) > 1 and (r[-1] - r[0]) / (len(r) - 1) <= 100 else 500   # lecture rapide : zones plus fines
            self.m["cadence_s"] = round(dtm, 2)
        if bons:
            t0 = bons[0]["t"]
            self.m["passages"].append({"date": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "rapport": self.rapport,
                                       "points": [{**p, "t": round(p["t"] - t0, 3)} for p in bons]})
            sauver(self.cle, self.test, self.m)
        tr = self.tranches()
        gagnees = sum(a != "ok" and x["etat"] == "ok" for a, x in zip(avant, tr))
        utile = gagnees or any(x["n"] > places.get(x["de"], x["n"]) for x in tr)       # au moins une mesure là où il en manque
        self.sans_progres = 0 if utile else self.sans_progres + 1
        self.essais += 1
        ok = sum(x["etat"] == "ok" for x in tr)
        if ok == len(tr):
            self.message = f"{TESTS[self.test]['titre']} : tout est mesuré."
        else:
            pourquoi = ("" if gagnees else "Accélération trop courte. " if len(pts) < 3 else "Mesures pas assez sûres. "
                        if len(bons) < len(pts) / 2 else "Encore une accélération pour confirmer"
                        + (", dans l'autre sens si possible. " if self.test == "puissance" else ". "))
            self.message = f"{pourquoi}{ok} zones sur {len(tr)} sont gardées. {consigne_conduite(tr)}"
        self.dire(self.message)
        return gagnees


SUIVI = {"actif": False}
_verrou = threading.Lock()


def executer(diag, file, preparer, dire, log, fin, maxi=2400):
    """Enchaîne les essais demandés pendant que la voiture roule. preparer(test) -> Essai ; fin(test, essai, complet)."""
    anciens = list(diag.actifs)
    try:
        for test in file:
            e = preparer(test)
            if e.fini():
                fin(test, e, True)
                continue
            diag.choisir([c["id"] for c in e.canaux.values()])
            with _verrou:
                SUIVI.update(actif=True, test=test, essai=e, perdu=False)
            dire(f"Essai {TESTS[test]['titre'].lower()}. {e.message}")
            debut = vu = time.time()
            while SUIVI.get("actif") and not e.fini() and time.time() - debut < maxi:
                if diag.session is None:
                    SUIVI["actif"] = False
                    log("Essai interrompu : l'interface est déconnectée. Ce qui a été mesuré est gardé.", "attention")
                    break
                neufs = [(t, v) for t, v in list(diag.live) if t > vu]
                for t, v in neufs:
                    vu = t
                    e.ajouter(t, v)
                if e.cours is not None and time.time() - vu > 4:
                    e.terminer()                              # plus de lecture en pleine accélération : on garde le début
                perdu = time.time() - vu > 8
                if perdu and not SUIVI["perdu"]:
                    log("Essai : plus aucune mesure ne remonte de la voiture. Vérifie l'interface ; rien n'est perdu.", "attention")
                SUIVI["perdu"] = perdu
                if e.sans_progres >= 3 or e.essais >= 10:
                    log(f"Essai {TESTS[test]['titre'].lower()} : je n'arrive pas à lire les dernières zones, je passe à la suite. Ce qui est "
                        "bon est gardé ; « Compléter » reprendra juste le reste.", "attention")
                    break
                time.sleep(0.1)
            if e.cours is not None:
                e.terminer()
            fin(test, e, e.fini())
            if not SUIVI.get("actif"):
                break
    finally:
        with _verrou:
            SUIVI["actif"] = False
        try:
            diag.choisir(anciens)                             # les paramètres affichés avant l'essai reviennent
        except Exception:  # noqa
            pass


def exporter(test, m, canaux, sw, dossier):
    """Log propre (mesures gardées seulement), réutilisable par l'expertise et les autres outils de MapGab."""
    f = Path(dossier) / f"{dt.datetime.now():%Y%m%d_%H%M%S}_essai_{test}_{sw or 'carto'}.csv"
    noms = {"regime": "Régime moteur (tr/min)", "pedale": "Position pédale accélérateur (%)", "turbo_cons": "Pression turbo demandée (mbar)",
            "turbo_mes": "Pression turbo mesurée (mbar)", "rail_cons": "Pression de rampe demandée (bar)",
            "rail_mes": "Pression de rampe mesurée (bar)", "vitesse": "Vitesse (km/h)"}
    cols, base, lignes = [s for s in canaux], 0.0, []
    for p in m["passages"]:
        for q in p["points"]:
            lignes.append([f"{base + q['t']:.2f}"] + ["" if q.get(s) is None else q[s] for s in cols])
        base += (p["points"][-1]["t"] if p["points"] else 0) + 5
    f.write_text("\ufeff" + "\n".join(";".join(map(str, l)) for l in [["Temps (s)"] + [noms[s] for s in cols]] + lignes), encoding="utf-8")
    return f.name
