"""Examen de « Tester ma carto » (voiture simulée) : python savoir/tests/test_essai.py"""
import random
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
from mapgab import essai as ES  # noqa: E402

CAN = [{"id": f"k{i}", "nom": n, "unite": u} for i, (n, u) in enumerate([
    ("Régime moteur", "tr/min"), ("Quantité injectée totale", "mm³/inj"), ("Régulateur pression (MPROP)", "%"),
    ("Pression de rampe mesurée", "bar"), ("Pression de rampe demandée", "bar"), ("Pression turbo demandée", "mbar"),
    ("Pression turbo mesurée", "mbar"), ("Fermeture vanne overboost", "%"), ("Position pédale accélérateur", "%"),
    ("Pression atmosphérique", "mbar")])]


def acceleration(can, t0, a=1300, b=4600, duree=10.0, dt=0.4, ecart=lambda r: 0, abime=0.0, pedale=100, h=None):
    """Mesures d'une accélération, encadrée de deux secondes pied levé."""
    h, out, t = h or random.Random(1), [], 0.0
    val = lambda p, r: {can[s]["id"]: x for s, x in {
        "regime": r, "pedale": p, "turbo_cons": 2400, "turbo_mes": 2400 + ecart(r) + h.uniform(-15, 15),
        "rail_cons": 1500, "rail_mes": 1500 + ecart(r) + h.uniform(-10, 10)}.items() if s in can}
    out += [(t0 + i * dt, val(0, a)) for i in range(3)]
    d = t0 + 3 * dt
    while t <= duree:
        v = val(pedale, a + (b - a) * t / duree)
        if h.random() < abime:
            k = h.choice([c["id"] for s, c in can.items() if s != "pedale"])
            v[k] = h.choice([None, 0, 65535])
        out.append((d + t, v))
        t += dt
    return out + [(d + t + i * dt, val(0, b - 300 * (i + 1))) for i in range(3)]


def main():
    ko, n = [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)
    h = random.Random(7)
    with tempfile.TemporaryDirectory() as tmp:
        ES.DOSSIER = Path(tmp)
        can, manque = ES.choisir_canaux("turbo", CAN)
        verifie("turbo : 4 paramètres exacts, rien de plus", not manque and [can[s]["nom"] for s in ES.TESTS["turbo"]["signaux"]] == [
            "Régime moteur", "Position pédale accélérateur", "Pression turbo demandée", "Pression turbo mesurée"])
        inj, m2 = ES.choisir_canaux("injection", CAN)
        verifie("injection : bonne rampe, pas le régulateur", not m2 and inj["rail_mes"]["nom"] == "Pression de rampe mesurée")
        verifie("paramètre absent annoncé", ES.choisir_canaux("turbo", CAN[:5])[1] != [])

        def rouler(e, **k):
            t = getattr(rouler, "t", 1000.0)
            pts = acceleration(e.canaux, t, h=h, **k)
            rouler.t = pts[-1][0] + 5
            for x in pts:
                e.ajouter(*x)
        ok = lambda e: [x["de"] for x in e.tranches() if x["etat"] == "ok"]
        # 1) lecture lente : trois ou quatre accélérations suffisent
        e = ES.Essai("turbo", can, "1037_lent")
        k = 0
        while not e.fini() and k < 8:
            rouler(e, dt=1.3)
            k += 1
        verifie(f"lecture lente (1,3 s) : fini en {k} accélérations", e.fini() and k <= 4)
        # 2) accélération coupée : seul le haut est redemandé, le bas n'est pas réécrit
        dits = []
        e = ES.Essai("turbo", can, "1037_coupe", dits.append)
        rouler(e, b=3000, duree=5)
        bas, avant = ok(e), [x for x in e.tranches() if x["etat"] == "ok"]
        verifie("accélération coupée : le bas est gardé", bas and max(bas) < 3000 and not e.fini())
        reste = [x["de"] for x in e.tranches() if x["etat"] != "ok"]
        verifie("seul le reste est redemandé, à voix haute", f"Il ne reste que {reste[0]} à 4500" in dits[-1])
        e = ES.Essai("turbo", can, "1037_coupe", dits.append)          # MapGab fermé puis relancé
        verifie("mémoire gardée après fermeture", ok(e) == bas)
        rouler(e, a=reste[0] - 500, b=4650, duree=8)
        verifie("complété en une accélération partielle", e.fini())
        verifie("zones déjà bonnes inchangées", all(
            y["valeur"] == x["valeur"] for x, y in zip(avant, e.tranches()) if x["de"] + 250 < reste[0] - 500))
        # 3) mesures abîmées : jamais gardées comme bonnes
        e = ES.Essai("turbo", can, "1037_abime")
        rouler(e, abime=0.5)
        verifie("mesures impossibles écartées", all(600 <= p["turbo_mes"] <= 4500 for q in e.m["passages"] for p in q["points"]))
        verifie("aucun écart inventé", all(abs(x["valeur"]) < 60 for x in e.tranches() if x["etat"] == "ok"))
        k = 1
        while not e.fini() and k < 8:
            rouler(e, abime=0.3)
            k += 1
        verifie("les zones mal lues finissent par être complétées", e.fini())
        e = ES.Essai("turbo", can, "1037_mou")
        rouler(e, pedale=60)
        verifie("pied pas au plancher : rien n'est enregistré", not e.m["passages"])
        faux = {"pas": 500, "passages": [{"points": [{"t": 1, "regime": 2600, "turbo_cons": 2400, "turbo_mes": 2400},
                                                     {"t": 2, "regime": 2700, "turbo_cons": 2400, "turbo_mes": 2900}]}]}
        verifie("deux mesures en désaccord : zone à refaire", ES.tranches("turbo", faux)[2]["etat"] == "a_refaire")
        # 4) verdicts
        def verdict(f, test="turbo", c=can):
            x = ES.Essai(test, c, f"1037_v{len(ko)}{n}")
            for _ in range(3):
                rouler(x, ecart=f)
            return ES.verdict(test, x.tranches(), {})
        verifie("tout va bien = vert", verdict(lambda r: 0)["niveau"] == "vert")
        v = verdict(lambda r: 220 if 2400 < r < 3100 else 0)
        verifie("dépassement turbo = rouge, avec la zone", v["niveau"] == "rouge" and "dépasse" in v["phrases"][0]["texte"])
        v = verdict(lambda r: -260 if r > 3900 else 0)
        verifie("turbo essoufflé = rouge", v["niveau"] == "rouge" and "n'atteint pas" in v["phrases"][0]["texte"])
        v = verdict(lambda r: -140 if r > 3400 else 0, "injection", inj)
        verifie("rampe qui décroche = rouge", v["niveau"] == "rouge" and "décroche" in v["phrases"][0]["texte"])
        verifie("aucune mesure = pas de verdict", ES.verdict("turbo", ES.tranches("turbo", {"passages": []}), {})["niveau"] == "gris")
        # 5) puissance : voiture de 1500 kg qui donne 150 ch constants, 3e à 23,5 km/h pour 1000 tr/min
        pui, _ = ES.choisir_canaux("puissance", CAN)
        e = ES.Essai("puissance", pui, "1037_ch", vehicule="ALFA_GT", rapport=3)
        from mapgab.diag import calculs as C
        for _ in range(2):
            vit, t = 1400 * 23.5 / 3600, 0.0
            base = getattr(rouler, "t", 0) + 5
            while vit * 3600 / 23.5 < 4400:
                if round(t / 0.01) % 50 == 0:
                    e.ajouter(base + t, {pui["regime"]["id"]: vit * 3600 / 23.5, pui["pedale"]["id"]: 100})
                f = 150 * 735.5 * 0.85 / vit - 0.5 * 1.2 * C.CDA * vit ** 2 - C.CRR * 1500 * 9.81
                vit += f / (1500 * C.INERTIE) * 0.01
                t += 0.01
            e.ajouter(base + t, {pui["regime"]["id"]: 4000, pui["pedale"]["id"]: 0})
            rouler.t = base + t
        tr = [x for x in e.tranches() if x["etat"] == "ok"]
        verifie(f"chevaux retrouvés à 12 % près ({[round(x['valeur']) for x in tr]})", len(tr) >= 3 and all(abs(x["valeur"] - 150) < 18 for x in tr))
        # 6) déroulé réel dans un fil, comme dans la voiture

        class Diag:
            session, actifs, live = object(), ["x"], deque(maxlen=3000)

            def choisir(self, ids):
                self.actifs = list(ids)
        d, fins = Diag(), []

        def voiture():
            for _ in range(4):
                for t, x in acceleration(can, time.time(), a=1100, duree=5, dt=0.05, h=h):
                    time.sleep(max(0, t - time.time()))
                    d.live.append((time.time(), x))
        threading.Thread(target=voiture, daemon=True).start()
        ES.SUIVI["actif"] = True
        ES.executer(d, ["turbo"], lambda t: ES.Essai(t, can, "1037_fil"), lambda t: None, lambda *a: None, lambda t, x, c: fins.append(c), maxi=30)
        verifie("déroulé complet : arrêt automatique", fins == [True] and not ES.SUIVI["actif"])
        verifie("paramètres d'avant remis", d.actifs == ["x"])
        from mapgab.diag.gestion import lire_log
        m = ES.charger("1037_fil", "turbo")
        L = lire_log(Path(tmp) / ES.exporter("turbo", m, can, "1037", tmp))
        verifie("log exporté relisible", len(L["colonnes"]) == 5 and len(L["donnees"][0]) == sum(len(p["points"]) for p in m["passages"]))
        # 7) zone impossible à lire : on n'insiste pas sans fin
        e = ES.Essai("injection", inj, "1037_boucle")
        for _ in range(4):
            rouler(e, a=2100)
        verifie("zones illisibles : arrêt après 3 accélérations inutiles", not e.fini() and e.sans_progres >= 3)
        ES.effacer("1037_fil", "turbo")
        verifie("tout refaire : mémoire effacée", not ES.charger("1037_fil", "turbo")["passages"])
    print("\n".join("✗ " + x for x in ko) or f"{n} contrôles de « Tester ma carto » : tout est bon")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
