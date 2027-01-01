"""Formes apprises livrées avec MapGab (communaute/formes/formes_reperes.json) : anonymes, et prudentes."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mapgab import maps, reperes as RP  # noqa: E402


def _formes():
    return json.loads(RP.FICHIER.read_text(encoding="utf-8"))


def test_anonymes():
    d = _formes()
    assert set(d) == {"format", "note", "formes"} and len(d["formes"]) > 500
    for x in d["formes"]:
        assert len(x) == 12 and (x[0] == "" or x[0] in RP.NOMS) and all(isinstance(v, (int, float)) for v in x[1:])


def _carte(f):
    """Carte fabriquée qui a exactement cette forme (axes réguliers, valeurs du mini au maxi)."""
    inv = lambda t: float(np.sign(t) * np.expm1(abs(t)))
    nx, ny = f[2], f[3]
    x0, x1, y0, y1, mn, mx = (round(inv(t)) for t in f[4:10])
    v = np.linspace(mn, mx, ny).round()[:, None].repeat(nx, 1)
    c = maps.Carte(0, 0, nx, ny, "<", "A", np.linspace(x0, x1, nx).round().astype(int).tolist(), np.linspace(y0, y1, ny).round().astype(int).tolist())
    return c, c.encoder(v)


def test_reconnait_et_se_tait():
    f = next(x for x in _formes()["formes"] if x[0] == "demande_conducteur" and x[3] > 4 and x[11] > .95)
    c, data = _carte(f)
    from mapgab.forme import caracteristiques
    t = RP.traits(caracteristiques(c, data))
    vrai, leurre = ["demande_conducteur", 1, c.nx, c.ny, *t], ["", 0, c.nx, c.ny, *t]
    loin = ["", 0, c.nx, c.ny, *[v + 5 for v in t]]
    assert RP.reconnaitre(data, [c], "EDC16", RP._tables([vrai, loin]))[0]["role"] == "demande_conducteur"
    assert RP.reconnaitre(data, [c], "EDC16", RP._tables([vrai, leurre])) == {}            # aussi proche d'une carte sans intérêt
    jumelle = ["consigne_turbo_2", 1, *vrai[2:]]
    r = RP.reconnaitre(data, [c], "EDC16", RP._tables([["consigne_turbo", 1, *vrai[2:]], jumelle, loin]))
    assert r[0]["role"] == "" and "à confirmer" in r[0]["nom"]                                # biturbo : on ne devine pas


def test_essence():
    assert RP.essence("Bosch ME7.5") and RP.essence("MEVD17") and not RP.essence("Bosch EDC16C39") and not RP.essence("PCR2.1")


def test_partage_entre_utilisateurs():
    """Forme venue d'un seul autre utilisateur : nommée, mais sans rôle tant que rien de vérifié ne va dans son sens."""
    f = next(x for x in _formes()["formes"] if x[0] == "demande_conducteur" and x[3] > 4 and x[11] > .95)
    c, data = _carte(f)
    from mapgab.forme import caracteristiques
    k = caracteristiques(c, data)
    p = {**{a: k[a] for a in ("nx", "ny", "ax", "ay", "x0", "x1", "y0", "y1", "vmin", "vmax")}, "role": "demande_conducteur", "famille": "repere-1"}
    a, b = RP._ligne(p, "o:a"), RP._ligne(p, "o:b")
    r = RP.reconnaitre(data, [c], "EDC16", RP._tables([a]))[0]
    assert r["role"] == "" and r["a_confirmer"] == 1
    assert RP.reconnaitre(data, [c], "EDC16", RP._tables([a, b]))[0]["role"] == "demande_conducteur"          # deux d'accord
    verifiee = ["demande_conducteur", 1, c.nx, c.ny, *[v + .1 for v in RP.traits(k)]]
    assert RP.reconnaitre(data, [c], "EDC16", RP._tables([a, verifiee]))[0]["role"] == "demande_conducteur"    # contrôle automatique
    faux = {**p, "role": "consigne_rail"}                                                                     # une erreur n'efface rien
    exact = ["demande_conducteur", 1, c.nx, c.ny, *RP.traits(k)]
    assert RP.reconnaitre(data, [c], "EDC16", RP._tables([RP._ligne(faux, "o:a"), exact]))[0]["role"] == "demande_conducteur"
    assert RP._ligne({**p, "x0": "abc"}) is None and RP._ligne({**p, "role": "<b>"}) is None


def test_place_du_turbo():
    """Conduite normale : la dernière demande du groupe, juste avant la pression maxi. Celles d'avant : régénération, sans rôle."""
    x = lambda t: {"type": t, "nom": "", "role": RP.NOMS[t.replace("_?", "")][1], "principale": False, "identique": False, "confiance": .9}
    o = RP._numeroter({0x1000: x("consigne_turbo"), 0x1244: x("consigne_turbo"), 0x1488: x("consigne_turbo_?"), 0x16CC: x("turbo_max"),
                       0x2A00: x("consigne_turbo"), 0x2C40: x("turbo_max")})
    assert [k for k, v in o.items() if v["role"] == "consigne_turbo"] == [0x1488] and [k for k, v in o.items() if v["role"] == "turbo_max"] == [0x16CC]
    assert o[0x2A00]["type"] == "consigne_turbo_2"
    o = RP._numeroter({0x1000: x("consigne_turbo_?"), 0x2A00: x("consigne_turbo"), 0x2C40: x("turbo_max")})       # maxi du 1er groupe inconnue
    assert o[0x2A00]["role"] == "" and o[0x2C40]["role"] == ""


def test_place_du_rail():
    x = lambda **k: {"type": "consigne_rail", "nom": "", "role": "consigne_rail", "principale": False, "identique": True, "confiance": .9, **k}
    o = RP._numeroter({0x1000: x(), 0x1400: x(), 0x1624: x(demarrage=True, role=""), 0x1868: x()})
    assert [k for k, v in o.items() if v["role"]] == [0x1868] and "démarrage" in o[0x1624]["nom"]


def test_place_couple_et_fumee():
    x = lambda t, **k: {"type": t, "nom": "", "role": t, "principale": False, "identique": True, "confiance": .9, **k}
    o = RP._numeroter({0x1000: x("limiteur_couple", courbe=True), 0x1056: x("limiteur_couple", courbe=True), 0x10AC: x("limiteur_couple", courbe=True),
                       0x2000: x("limiteur_fumee", bornes=(4600., 11000.)), 0x2244: x("limiteur_fumee", bornes=(6000., 25000.)),
                       0x2488: x("limiteur_fumee", bornes=(4600., 11000.)), 0x2C00: x("couple_vers_quantite"), 0x2E44: x("couple_vers_quantite"),
                       0x3328: x("couple_vers_quantite")})
    assert [k for k, v in o.items() if v["role"]] == [0x10AC, 0x2000, 0x2488, 0x2E44]


def test_packs_appliques_seuls():
    from mapgab import packs as PK
    for sw, x in PK.index().items():
        if x.get("reserve"):
            continue
        cartes = []
        for _, adr, lig, col in PK.TABLE.findall(PK.chemin(sw).read_text(encoding="utf-8")):
            nx, ny = (int(lig), int(col)) if int(lig) > 1 else (int(col), 1)
            cartes.append(maps.Carte(int(adr, 16) - 4, int(adr, 16), nx, ny, ">", "A"))
        data = sw.encode() + b"\0" * 64
        assert len(PK.structure(data, cartes)) == len(cartes) == x["cartes"], sw
        assert PK.structure(data, [maps.Carte(c.offset + 2, c.data_offset + 2, c.nx, c.ny, ">", "A") for c in cartes]) == {}   # décalé


if __name__ == "__main__":
    for n, t in list(globals().items()):
        if n.startswith("test_"):
            t()
            print("ok", n)
