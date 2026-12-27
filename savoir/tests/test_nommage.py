"""Examen des noms de cartes, du certificat de log et des map packs partagés (sans IA, sans Internet, sans voiture) :
python savoir/tests/test_nommage.py. Il lui faut une lecture d'origine EDC16 avec un profil complet dans « fichiers/origine »."""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RACINE), str(Path(__file__).resolve().parent)]
from mapgab import certificat as CE, consensus as CS, contributions as CB, definitions as DF, identlog, mappack, nommage as N  # noqa: E402
from mapgab import packs as PK, profils as P, recette  # noqa: E402
from mapgab.diag.gestion import lire_log  # noqa: E402
from mapgab.identlog import _bilineaire, _interp  # noqa: E402
from mapgab.maps import trouver_cartes  # noqa: E402
from test_reglages import une_origine  # noqa: E402


def main():
    x = une_origine()
    if x is None:
        print("Examen des noms ignoré : pas de lecture d'origine EDC16 avec un profil complet")
        return 0
    ori, sw, prof = x
    cartes, ko, n = trouver_cartes(ori, courbes=True), [], 0
    par = {c.offset: c for c in cartes}

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)

    # ---- noms
    st = N.par_structure(ori, cartes)
    verifie("au moins 20 cartes nommées, dont 15 sûres", len(st) >= 20 and sum(x["niveau"] == N.SUR for x in st.values()) >= 15)
    for role in P.ROLES:
        for a in P.adresses(prof, role):
            t = next((x["type"] for o, x in st.items() if a in (o, par[o].data_offset)), None)
            verifie(f"{role} : même carte que le profil", t is None or N.TYPES[t][4] == role)
    verifie("rien de nommé sur des octets au hasard", not N.par_structure(b"\x01\x02" * 4096, []))
    noms = N.nommer(ori, cartes, prof, {}, profil_sur=True)
    verifie("tout le profil est nommé", all(any(a in (o, par[o].data_offset) for o in noms) for r in P.ROLES for a in P.adresses(prof, r)
                                           if any(a in (c.offset, c.data_offset) for c in cartes)))
    verifie("un niveau et une raison partout", all(v["niveau"] in (N.SUR, N.PROBABLE) and v["raison"] and v["nom"] for v in noms.values()))
    o1 = next(iter(st))
    verifie("un log l'emporte", N.nommer(ori, cartes, {}, {o1: {"nom": "Essai", "source": "log", "role": "", "confiance": 1}})[o1]["raison"]
            == "prouvée par ton log")
    libre = next(c.offset for c in cartes if c.offset not in noms and c.ny > 1)
    douteux = {libre: {"nom": "Peut-être", "source": "communauté (log, NON CONFIRMÉ : 1 source)", "role": "", "confiance": .5, "non_confirme": True}}
    verifie("une source non confirmée ne nomme rien", libre not in N.nommer(ori, cartes, {}, douteux))

    class Faux:                                           # nom venu d'une définition trop éloignée, posé sur une carte sûre
        nom, confiance = "AirCtl_mDesLim_MAP", .94
    s1 = next(o for o, x in st.items() if x["niveau"] == N.SUR)
    Faux.offset, Faux.data_offset = s1, par[s1].data_offset
    verifie("un nom sûr n'est pas remplacé par une définition d'à côté", N.nommer(ori, cartes, {}, {}, [Faux], "proche", "x")[s1]["nom"] != Faux.nom)
    verifie("une vraie définition du fichier l'emporte", N.nommer(ori, cartes, {}, {}, [type("V", (Faux,), {"confiance": 1.0})], "correspond", "x")[s1]["nom"] == Faux.nom)

    # ---- pistes de la bibliothèque : le contenu décide
    from mapgab import pistes as PI
    from mapgab.maps import Carte

    def essai(nom, z, x=range(500, 4500, 500), y=range(0, 8000, 1000), conf=1.0, source="winols"):
        z, x, y = np.asarray(z).astype(">u2"), list(x), list(y)
        k = Carte(0, 0, len(x), len(y), ">", "B", x, y)
        return N.nommer(z.T.tobytes() + bytes(64), [k], {}, {0: {"nom": nom, "source": source, "role": "consigne_rail", "confiance": conf}}).get(0, {})
    X, Y = np.meshgrid(np.arange(500, 4500, 500), np.arange(0, 8000, 1000))
    r = essai("Limiteur de couple maximum", np.full((8, 8), 8192))
    verifie("facteur 1 partout : table neutre, sans rôle", r["nom"].startswith("Table neutre") and not r["role"])
    verifie("sortie = entrée : table neutre", essai("RCO ALS", Y)["nom"] == "Table neutre (RCO ALS)")
    r = essai("EGSys_tManfStat_MAP", 3800 + Y * .7)
    verifie("température crédible : probable, en français, nom d'origine gardé", r["niveau"] == N.PROBABLE and "température" in r["nom"] and "EGSys_tManfStat_MAP" in r["raison"])
    r = essai("EGSys_tManfStat_MAP", 10 + Y * .01)
    verifie("température impossible : nom écarté", r["niveau"] == "" and "écarté" in r["raison"] and not r["role"])
    verifie("numéros de mode : pas des durées", essai("Table temps injection", 1 + (Y > 3000))["niveau"] == "")
    verifie("pourcentage : pas une pression de turbo", "ailettes" in essai("Pression Turbo", np.minimum(8192, 2000 + Y + X * .3))["nom"])
    verifie("rien pour trancher : simple piste", essai("ASMod_dmIndAirRef_MAP", 2000 + X * .2)["niveau"] == N.PISTE)
    verifie("nom d'un autre logiciel non vérifié : rien", not essai("ASMod_dmIndAirRef_MAP", 2000 + X * .2, source="A2L x.a2l"))
    verifie("nom d'un autre logiciel : une table neutre ne suffit pas", not essai("InjCrv_facMIETSCor_MAP", np.full((8, 8), 8192), source="A2L x.a2l"))
    verifie("une limite constante n'est pas neutre", "neutre" not in essai("HPUn_qBalLim_MAP", np.full((8, 8), 10000))["nom"])
    verifie("traduction d'un nom constructeur", PI.traduire("InjCrv_phiMI1Max_MAP") == "Injection : angle, maxi, injection principale"
            and PI.traduire("CARTE_12") is None)

    # ---- bilan
    tout = set(P.ROLES)
    verifie("rien ne manque : aucun log proposé", not N.bilan(noms, tout)["log"] and "possible" not in N.bilan(noms, tout)["texte"])
    b = N.bilan(noms, tout - {"consigne_turbo", "turbo_max"})
    verifie("log proposé pour le seul manque prouvable", len(b["log"]) == 1 and len(b["manque"]) == 2 and "ne suffit pas" in b["texte"])

    # ---- définition glissée
    class D:                                              # carte d'une définition, réduite à ce que le contrôle regarde
        def __init__(self, c, decale=0):
            self.nom, self.offset, self.data_offset, self.nx, self.ny = "X", c.offset + decale, c.data_offset + decale, c.nx, c.ny
            self.fin, self.axe_x, self.axe_y, self.confiance = c.fin + decale, list(c.axe_x), list(c.axe_y), 1.0
    gr = [c for c in cartes if c.nx >= 4 and c.ny >= 4][:60]
    etat = lambda l: N.concordance(l, cartes)
    verifie("définition du bon fichier", etat([D(c) for c in gr])[0] == "correspond")
    e, garde = etat([D(c, 0 if i % 3 == 0 else 30) for i, c in enumerate(gr)])
    verifie("version proche : seules les bonnes cartes restent", e == "proche" and all(d.data_offset in {c.data_offset for c in gr} for d in garde))
    verifie("mauvais fichier : rien", etat([D(c, 30) for c in gr]) == ("non", []))

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        # ---- log signé : conduite inventée d'après la vraie carte de turbo demandé
        c = par[next(o for o in par if any(a in (o, par[o].data_offset) for a in P.adresses(prof, "consigne_turbo")))]
        rng = np.random.default_rng(3)
        r = np.clip(np.cumsum(rng.normal(0, 90, 900)) + 2400, 900, 4400)
        q = np.clip(np.cumsum(rng.normal(0, 4, 900)) + 35, 5, 68)
        v = _bilineaire(np.asarray(c.lire(ori)).astype(float), _interp(c.axe_x, r), _interp(c.axe_y, q * 100))
        f = t / "log_essai.csv"
        f.write_text("Temps (s);Régime moteur;Quantité injectée totale;Pression turbo demandée\n" + "\n".join(
            f"{i * .3:.1f};{a:.0f};{b_:.2f};{w:.0f}" for i, (a, b_, w) in enumerate(zip(r, q, v))), encoding="utf-8")
        verifie("démonstration jamais signée", not CE.signer(f, "demo", ["a"], {}) and CE.lire(f) is None)
        CE.signer(f, "can", ["a", "b"], {"vin": "ZAR93700005123456", "logiciel": f"{sw} P_1"})
        fiche = Path(str(f) + ".signature.json").read_text(encoding="utf-8")
        verifie("signature reconnue, sans châssis", (CE.lire(f) or {}).get("logiciel_voiture") == sw and "ZAR" not in fiche)
        res = identlog.identifier(cartes, ori, lire_log(f))
        k = next((x["candidats"][0] for x in res["cibles"] if x["role"] == "consigne_turbo" and x["candidats"]), {})
        pr = k.get("preuve") or {}
        verifie("le log retrouve la carte et donne sa preuve", par.get(k.get("offset")) is not None and CE.valable(pr))
        verifie("résultat lisible par l'écran (JSON)", bool(json.dumps(res, default=None)))
        k_c = par.get(k.get("offset"), c)
        verifie("preuve refaite sur le même fichier", CE.refaire(pr, k_c, ori) > .99)
        d = bytearray(ori)
        recette.appliquer(d, {**prof, "moteur": {**P.MOTEUR_DEFAUT, **prof["moteur"]}}, "1", [], log=lambda *a: None, cartes=cartes)
        verifie("preuve reconnue aussi sur une carto préparée", CE.refaire(pr, k_c, bytes(d)) >= CE.R2_MINI)
        autre = next(x for x in cartes if (x.nx, x.ny) == (k_c.nx, k_c.ny) and st.get(x.offset, {}).get("type") not in ("consigne_turbo", None))
        verifie("preuve refusée par une autre carte", CE.refaire(pr, autre, ori) < CE.R2_MINI)
        f.write_text(f.read_text(encoding="utf-8") + "\n1;2;3;4", encoding="utf-8")
        verifie("log retouché : plus de signature", CE.lire(f) is None)

        # ---- partage : un log MapGab suffit seul, un autre logiciel doit être croisé
        carte = {"nom": "Turbo", "nx": k_c.nx, "ny": k_c.ny}
        vote = lambda *l: (CS.statuer_roles([(sw, "0x10", ro, x, org, False) for ro, x, org in l]).get(sw) or {}).get("0x10", {})
        verifie("certificat : une personne suffit", vote(("consigne_turbo", {**carte, "preuve": pr}, "a")).get("statut") == "certifiee")
        verifie("autre logiciel : une source ne suffit pas", vote(("consigne_turbo", carte, "a")).get("statut") == "non_confirmee")
        verifie("autre logiciel : deux sources", vote(("consigne_turbo", carte, "a"), ("consigne_turbo", carte, "b")).get("statut") == "confirmee")
        verifie("le certificat n'est pas battu par un avis sans preuve", vote(
            ("consigne_turbo", {**carte, "preuve": pr}, "a"), ("turbo_max", carte, "b"), ("turbo_max", carte, "c")).get("role") == "consigne_turbo")
        verifie("fausse preuve ignorée", vote(("consigne_turbo", {**carte, "preuve": {"pts": [[1, 2, "x"]] * 30}}, "a")).get("statut") == "non_confirmee")
        CB.LOCAL, CB.COMMUN, PK.DOSSIER, PK.INDEX = t / "local.json", t / "commun", t / "packs", t / "packs" / "index.json"
        CB.COMMUN.mkdir()
        CB.noter_role(sw, "EDC16C39", k_c, "consigne_turbo", "Turbo", preuve=pr)
        l = PK.cartes_partageables(ori, cartes)
        CB.noter_structure(sw, "EDC16C39", l)
        envoi = CB.a_partager()
        (CB.COMMUN / "logs_0123456789.json").write_text(json.dumps(envoi), encoding="utf-8")
        verifie("rien de privé dans l'envoi", not any(m in json.dumps(envoi).lower() for m in ("zar", "vin", "date", "gps", "csv", "chemin")))
        verifie("reçu et contrôlé ailleurs", CB.reconnaitre(sw, cartes, ori).get(k_c.offset, {}).get("statut") == "certifiee")
        plat = bytearray(ori)
        plat[k_c.data_offset:k_c.fin] = np.random.default_rng(1).integers(0, 255, k_c.fin - k_c.data_offset, dtype=np.uint8).tobytes()
        verifie("fichier différent : carte non utilisée", CB.reconnaitre(sw, cartes, bytes(plat)).get(k_c.offset, {}).get("statut") == "ailleurs")

        # ---- map packs partagés
        PK.collecter(lambda *a: None)
        verifie("pack d'une seule source non confirmée : pas créé", not PK.index())
        p = PK.ecrire(sw, "EDC16C39", l, "Essai")
        verifie("pack écrit et retrouvé", p is not None and PK.chemin(sw) == p.resolve() and PK.chemin("../x") is None)
        verifie("pack identique : pas réécrit", PK.ecrire(sw, "EDC16C39", l, "Essai") is None)
        cs, _ = DF.instancier(DF.lire_definition(str(p)), ori, 0)
        pd = {c.data_offset: c for c in cartes}
        verifie("pack relu à l'identique", len(cs) == len(l) and all(
            (np.asarray(d_.lire(ori)).T if pd[d_.data_offset].ny > 1 else np.asarray(d_.lire(ori))).astype(np.uint16).tolist()
            == pd[d_.data_offset].lire(ori).tolist() for d_ in cs))
        verifie("pack accepté comme définition du fichier", N.concordance(cs, cartes)[0] == "correspond")
        if mappack.disponible() and sys.platform == "win32":
            kp = mappack.convertir(p, t / "essai.kp")
            verifie("pack partagé converti pour WinOLS", kp.exists() and kp.stat().st_size > 2000)
    verifie("rôle retrouvé même sans la flèche (WinOLS)", N.role_du_nom("Conversion couple -> gazole") == "couple_vers_quantite")
    m = mappack.modele(cartes, prof, "essai", sw, noms)
    verifie("export WinOLS : noms, dossiers et unités", sum(o["key"].split("_")[0] in {v["nom"].replace("→", "->") for v in noms.values()}
                                                           for o in m["objects"]) >= len(noms) * .9 and any(c["name"] == "Turbo" for c in m["categories"])
            and all(o["description"].startswith(o["key"].rstrip("_")) for o in m["objects"] if o["description"].endswith("]")))
    # ---- une définition glissée ajoute des noms, elle ne change jamais un réglage
    from mapgab.serveur import Session
    s = Session()
    s.base, s.defs = ori, []
    avant = [(c.offset, c.data_offset) for c in s.calculs]
    d1 = D(cartes[5])
    d1.offset = d1.data_offset
    s.defs, s._cartes = [d1], None
    verifie("définition : mêmes cartes pour les calculs", [(c.offset, c.data_offset) for c in s.calculs] == avant)
    verifie("définition : la carte se retrouve par son ancienne adresse", s.carte(cartes[5].offset) is d1)
    for sw_, v in json.loads((RACINE / "communaute/packs/index.json").read_text(encoding="utf-8"))["packs"].items() if \
            (RACINE / "communaute/packs/index.json").exists() else []:
        verifie(f"pack {sw_} présent", (RACINE / "communaute/packs" / v["fichier"]).exists())

    print(f"Examen des noms, du certificat et des packs : {n - len(ko)}/{n}" + ("" if not ko else " — ÉCHEC : " + " ; ".join(ko)))
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
