"""Examen du mode « Éthanol » (sans voiture) : python savoir/tests/test_ethanol.py"""
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
from mapgab import ethanol as ET  # noqa: E402
from mapgab.definitions import CarteDef  # noqa: E402

T = lambda v: 0.75 * v - 48                      # température codée sur 8 bits


def fichier():
    d = bytearray(b"\x55" * 4000)
    mk = lambda nom, o, n, m, dt, x, y=(), **k: CarteDef(nom, "", o, o, n, m, dt, "row", x, y, source="A2L", **k)
    tco = [24, 44, 64, 84, 104, 144]             # -30, -15, 0, 15, 30, 60 °C
    l = {"base": mk("ip_tib__n__maf", 100, 4, 3, ">u2", [800, 2000, 4000, 6000], [100, 200, 300], conv=lambda v: v * .004, unite="ms"),
         "cst": mk("ip_ti_cst__tco", 200, 6, 1, ">u2", tco, conv=lambda v: v * .004, conv_x=T, unite="ms", unite_x="°C"),
         "ast": mk("ip_fac_ast__tco", 300, 6, 1, "u1", tco, conv=lambda v: v / 128, conv_x=T, unite_x="°C"),
         "sans_unite": mk("ip_ti_cst_2__tco", 350, 6, 1, ">u2", tco),
         "autre": mk("ip_iga__n__maf", 400, 4, 3, "u1", [800, 2000, 4000, 6000], [100, 200, 300])}
    for c, v in (("base", np.linspace(500, 3000, 12).reshape(3, 4)), ("cst", [[9000, 6000, 4000, 2500, 1800, 1200]]),
                 ("ast", [[180, 170, 160, 150, 140, 130]]), ("sans_unite", [[900, 800, 700, 600, 500, 400]]), ("autre", np.full((3, 4), 90))):
        d[l[c].data_offset:l[c].fin] = l[c].encoder(v)
    return bytes(d), l


def main():
    ko, n = [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)

    def refuse(f):
        try:
            f()
        except ValueError:
            return True
        return False
    k = lambda p, **a: ET.calcul(p, **a)
    verifie("rapport E85 / essence ≈ 1,49", abs(ET.besoin(85) - 1.491) < .003)
    verifie("0 % d'E85 : rien à changer", k(0)["facteur"] == 1)
    verifie("30 % d'E85 d'hiver = 28 % réels", k(30)["taux_reel"] == 28)
    verifie("100 % d'E85 d'hiver ≈ +32 %", 31 < k(100)["carburant_pct"] < 33)
    verifie("100 % d'E85 d'été ≈ +39 %", 38.5 < k(100, saison="ete")["carburant_pct"] < 40)
    verifie("croissant avec le pourcentage", all(k(p)["facteur"] < k(p + 5)["facteur"] for p in range(0, 100, 5)))
    verifie("le mélange choisi est dans la plage tolérée", all(k(p)["melange_min"] <= p <= k(p)["melange_max"] for p in range(0, 101, 5)))
    verifie("100 % : l'essence seule est hors plage", k(100)["melange_min"] > 0)
    inj = k(100, saison="ete", ms=14, regime=5500, part_actuelle=30)["injecteurs"]
    verifie("injecteurs : 14 ms à 5500 = 64 %, puis 79–84 %", inj["avant"] == 64 and 79 <= inj["apres"] <= 84)
    verifie("valeurs folles refusées", refuse(lambda: k(120)) and refuse(lambda: k(30, saison="?")) and refuse(lambda: k(30, mesure=20))
            and refuse(lambda: k(30, essence=50)))
    base, l = fichier()
    roles = ET.reperer(l.values(), {})
    verifie("rôles trouvés par leur nom", {r: len(v) for r, v in roles.items()} == {"injection": 1, "demarrage": 2, "apres": 1})
    t = bytearray(base)
    j, r = ET.appliquer(t, base, roles, 100)
    f = r["facteur"]
    rap = lambda c: l[c].lire(bytes(t)).astype(float) / l[c].lire(base)
    verifie("injection : + le carburant nécessaire partout", np.allclose(rap("base"), f, atol=.002))
    cst = rap("cst").ravel()
    verifie("démarrage : plus à froid qu'à chaud", (np.diff(cst) <= .001).all() and cst[0] > f * 1.5 and abs(cst[-1] - f) < .002)
    verifie("démarrage à 0 °C, E85 pur : environ ×2, comme les réglages publiés", 1.8 < np.interp(0, [-30, -15, 0, 15, 30, 60], cst) < 2.1)
    verifie("après démarrage : facteur seul, sans recompter le carburant", rap("ast").max() < 1.35 and abs(rap("ast").ravel()[-1] - 1) < .01)
    verifie("noms Siemens et Bosch", [ET.role_du_nom(x) for x in ("ip_tipr_cst__tco", "ip_ti_cst__n__tco", "ip_ti_cast__tia__tco", "ip_ti_wup__n__maf",
            "ip_ti_slow_wf_thd_min__tco", "ip_ti_tco_1_pl_ivvt_1__n__maf", "KRKTE", "FKSTT", "KFFWL", "KFWKSTT", "ip_iga__n__maf", "ip_ti_fl__n")]
            == ["preinjection", "demarrage", "apres", "chauffe", "parois", "injection", "constante", "demarrage_facteur", "chauffe", "", "", ""])
    verifie("température sans unité : carte laissée telle quelle", np.allclose(rap("sans_unite"), 1) and any("ip_ti_cst_2" in x for x in r["conseils"]))
    verifie("allumage intact", np.allclose(rap("autre"), 1))
    zones = [(c.data_offset, c.fin) for c in (l["base"], l["cst"], l["ast"])]
    verifie("rien d'autre n'a bougé", all(t[i] == base[i] for i in range(len(base)) if not any(a <= i < b for a, b in zones)))
    ET.appliquer(t, base, roles, 30)
    u = bytearray(base)
    ET.appliquer(u, base, roles, 30)
    verifie("changer de % ne s'ajoute pas", t == u)
    ET.appliquer(t, base, roles, 0)
    verifie("revenir à 0 % rend l'origine", bytes(t) == base)
    av = bytearray(base)
    verifie("sans carte carburant : refusé, rien d'écrit", refuse(lambda: ET.appliquer(av, base, {"demarrage": roles["demarrage"]}, 30)) and av == base)
    c1 = ET.Valeur("KRKTE", 500, ">u2")
    plein = bytearray(base)
    plein[500:502] = c1.encoder([[60000]])
    p2 = bytearray(plein)
    verifie("dépassement de la valeur maxi : refusé, rien d'écrit", refuse(lambda: ET.appliquer(p2, plein, {"constante": [c1]}, 100)) and p2 == plein)
    plein[500:502] = c1.encoder([[1000]])
    p2 = bytearray(plein)
    ET.appliquer(p2, plein, {**roles, "constante": [c1]}, 100)
    verifie("constante : carburant mis à un seul endroit", abs(c1.lire(p2)[0, 0] / 1000 - f) < .001 and np.array_equal(l["base"].lire(bytes(p2)), l["base"].lire(bytes(plein))))
    decal = CarteDef("ip_tib_1__n__maf", "", 600, 600, 3, 1, ">u2", "row", [1, 2, 3], [], conv=lambda v: v * .01 + 2, source="A2L")
    dd = bytearray(base)
    dd[600:606] = decal.encoder([[100, 200, 300]])
    d2 = bytearray(dd)
    ET.appliquer(d2, dd, {"injection": [decal]}, 100)
    reel = lambda x: decal.lire(bytes(x)).astype(float) * .01 + 2
    verifie("unité avec décalage : la valeur réelle suit", np.allclose(reel(d2) / reel(dd), f, atol=.003))
    verifie("adresse choisie à la main", ET.reperer(l.values(), {"ethanol": {"injection": [{"adresse": hex(400)}]}})["injection"][0] is l["autre"])
    a2l = {"format": "A2L", "big": False, "layouts": {"K": {"FNC_VALUES": (1, "UWORD", "")}}, "convs": {"c": (lambda v: v * .0001, "ms/%")},
           "carac": [{"nom": "KRKTE", "type": "VALUE", "adr": 0x10000 + 500, "layout": "K", "conv": "c", "bo": None}]}
    v = ET.constantes(a2l, base, 0x10000)
    verifie("KRKTE lue dans un A2L", len(v) == 1 and v[0].offset == 500 and v[0].dt == np.dtype("<u2"))
    dam = {"format": "DAMOS", "entrees": {1: {"nom": "KRKTE", "type": 1, "adr": 0x800000 + 500, "SPW": ["256", "1", "0", "0.544"]}}}
    v = ET.constantes(dam, base, 0x800000)
    verifie("KRKTE lue dans un DAMOS (8 bits)", len(v) == 1 and v[0].dt == np.dtype("u1") and abs(v[0].conv(255) - .544) < .001)
    import tempfile
    from pathlib import Path
    from mapgab import definitions as DF
    with tempfile.TemporaryDirectory() as td:
        x = Path(td) / "a.xdf"
        x.write_text('<XDFFORMAT><XDFHEADER><description>fichier=LOGICIEL_0001</description></XDFHEADER><XDFCONSTANT><title>KRKTE</title>'
                     '<EMBEDDEDDATA mmedtypeflags="0x02" mmedaddress="0x1F4" mmedelementsizebits="16"/><MATH equation="X"/></XDFCONSTANT></XDFFORMAT>')
        D = DF.lire_xdf(x)
        v = ET.constantes(D, base, 0)
        verifie("KRKTE lue dans un XDF", len(v) == 1 and v[0].offset == 500 and v[0].dt == np.dtype("<u2"))
        verifie("XDF réservé à un seul logiciel", D["exclusif"] and D["epk"] == "LOGICIEL_0001")
    from mapgab import packs as PK
    r = [v["reserve"] for v in PK.index().values() if v.get("reserve")]
    verifie("map packs réservés : trouvés par l'identifiant du fichier, jamais sur un autre", r and all(
        [Path(x).suffix for x in PK.reserves(b"\xff" * 50 + i.encode() + b"\xff" * 50)] == [".xdf"]
        and DF.lire_xdf(PK.reserves(i.encode())[0])["epk"] == i for i in r) and not PK.reserves(bytes(base)))
    temps = CarteDef("ip_ti_cst__n__tco", "", 720, 720, 4, 1, "<u2", "row", [-10, 0, 20, 90], [], unite_x="°C", source="XDF")
    dt = bytearray(base)
    dt[500:502], dt[720:728] = c1.encoder([[1000]]), temps.encoder([[20000, 15000, 6000, 2000]])
    d4 = bytearray(dt)
    _, rt = ET.appliquer(d4, dt, {"constante": [c1], "demarrage": [temps]}, 30)
    verifie("Siemens : temps au démarreur corrigé en plus de la constante", abs(temps.lire(bytes(d4))[0, 3] / 2000 - rt["facteur"]) < .001)
    sonde = CarteDef("FKSTT", "", 700, 700, 4, 1, "u1", "row", [24, 64, 104, 144], [], conv=lambda v: v / 4, conv_x=T, source="DAMOS")
    regime = CarteDef("FKSTT", "", 700, 700, 4, 1, "u1", "row", [24, 64, 104, 144], [], conv=lambda v: v / 4, conv_x=lambda v: v * 40, source="DAMOS")
    verifie("axe de température reconnu à son échelle, axe de régime refusé", ET._temperature(sonde)[0] is not None and ET._temperature(regime)[0] is None)
    ds = bytearray(base)
    ds[700:704] = sonde.encoder([[250, 200, 60, 20]])
    d3 = bytearray(ds)
    _, rs = ET.appliquer(d3, ds, {"constante": [ET.Valeur("KRKTE", 500, "u1")], "demarrage_facteur": [sonde]}, 100)
    verifie("facteur de démarrage qui bute : écrêté et signalé", d3[700] == 255 and any("maximum" in x for x in rs["conseils"]))
    verifie("flex : pas d'affirmation sans preuve", ET.flex(["KRKTE"])["etat"] == "non" and ET.flex(["FlexFuel_x"])["etat"] == "indice"
            and ET.flex(["Ethanol_a", "Ethanol_b", "FFV_c"])["etat"] == "probable")
    print(f"{n - len(ko)}/{n} réussis" + ("" if not ko else "\nÉCHECS :\n- " + "\n- ".join(ko)))
    return not ko


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
