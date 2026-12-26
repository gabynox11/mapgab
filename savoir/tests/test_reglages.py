"""Examen des réglages (sans IA, sans Internet, sans voiture) : python savoir/tests/test_reglages.py
Chaque erreur trouvée un jour devient un contrôle ici. Il lui faut une lecture d'origine avec un profil complet dans
« fichiers/origine » ; sans elle, l'examen est ignoré (les cartos ne sont pas publiées)."""
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
from mapgab import banc, objectif as OB, origine as OG, profils as P, recette  # noqa: E402
from mapgab.expertise import MARQUES_MODIF  # noqa: E402
from mapgab.maps import trouver_cartes  # noqa: E402

COMPLET = {"intercooler": True, "ligne": True, "embrayage_nm": 0}


def une_origine():
    d = RACINE / "fichiers" / "origine"
    for p in sorted(d.glob("*")) if d.is_dir() else []:
        if p.is_file() and 200_000 < p.stat().st_size <= 8_388_608 and not MARQUES_MODIF.search(p.name):
            data = p.read_bytes()
            sw = P.numero_logiciel(data)
            if sw and (P.DOSSIER / f"{sw}.json").exists():
                _, prof = P.charger(data)
                if not P.manquants(prof) and P.adresses(prof, "turbo_max") and b"EDC16" in data:
                    return data, sw, prof
    return None


def main():
    x = une_origine()
    if x is None:
        print("Examen des réglages ignoré : pas de lecture d'origine EDC16 avec un profil complet")
        return 0
    ori, sw, prof = x
    prof = {**prof, "moteur": {**P.MOTEUR_DEFAUT, **prof["moteur"], "palier_valide": 0}}
    M, cartes, ko, n = prof["moteur"], trouver_cartes(ori, courbes=True), [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)

    def stage(base, s):
        d, j = bytearray(base), []
        recette.appliquer(d, prof, s, j, log=lambda *a: None, cartes=cartes, materiel=COMPLET)
        return bytes(d)

    pts = lambda r: {p["regime"]: p for p in r["points"] if 1500 <= p["regime"] <= 4750}
    s1, s2 = stage(ori, "1"), stage(ori, "2")
    O = pts(banc.simuler(ori, prof, cartes))

    # 1) une carto modifiée est reconnue, comparée à la vraie origine, et jamais interdite
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "lecture").write_bytes(ori)
        (t / "essai").write_bytes(s2)              # le nom ne dit rien : c'est le contenu qui compte
        a = lambda d, f: OG.analyser(d, t / f, prof, cartes, sw, t, chercher_biblio=False)
        r = a(s2, "essai")
        verifie("stage 2 reconnu comme modifié", r["etat"] == "modifiee" and r["origine"] == ori)
        verifie("message d'avertissement clair", "éviter" in r["texte"])
        verifie("l'origine n'est pas accusée d'être modifiée", a(ori, "lecture")["etat"] not in OG.AVERTIR)
        v = bytearray(ori)
        v[-4:] = b"\1\2\3\4"
        verifie("un checksum différent ne fait pas une carto modifiée", a(bytes(v), "autre")["etat"] == "proche")
        verifie("un stage reste possible par-dessus", stage(s2, "2") != s2)
    if M.get("puissance_origine_ch"):
        seul = banc.banc(s2, prof, ori)["resume"]["puissance_ch"]
        verifie("un stage 2 n'est plus affiché à la puissance d'origine", seul > M["puissance_origine_ch"] * 1.05)
        cale = banc.banc(s2, prof, data_origine=ori)["resume"]["puissance_ch"]
        verifie("même puissance avec ou sans la courbe d'origine", abs(cale - seul) < 0.5)

    # 2) alertes régime par régime : « déjà présent » seulement là où l'origine a vraiment le défaut
    pire = bytearray(ori)
    for c in OB._roles(prof, cartes)["limiteur_fumee"]:
        pire[c.data_offset:c.fin] = c.encoder(c.lire(ori) * 0.0 + 950)
    al = [x["texte"] for x in banc.banc(bytes(pire), prof, ori)["alertes"]]
    verifie("un défaut créé en haut est annoncé comme créé", any("créé par la modification" in x for x in al))
    verifie("lambda sous 1 = danger", any(x["niveau"] == "danger" for x in banc.banc(bytes(pire), prof, ori)["alertes"]))
    long = bytearray(ori)
    for a_ in P.adresses(prof, "duree_injection"):
        c = OG._carte(cartes, a_)
        long[c.data_offset:c.fin] = c.encoder(c.lire(ori) * 1.10)
    verifie("durée d'injection rallongée : gazole caché signalé",
            any("Durée d'injection rallongée" in x["texte"] for x in banc.banc(bytes(long), prof, ori)["alertes"]))

    # 3) les stages : turbo qui redescend, pas de marche à la pédale ni de cassure
    p2 = pts(banc.simuler(s2, prof, cartes))
    verifie("stage 2 : le turbo redescend en haut comme sur l'origine", p2[4500]["turbo_mbar"] <= O[4500]["turbo_mbar"] * 1.11)
    verifie("stage 2 : lambda jamais sous l'origine et le plancher",
            all(p2[r]["lambda"] >= min(O[r]["lambda"], M["lambda_mini"]) - 0.01 for r in p2))
    for nom, d in (("stage 1", s1), ("stage 2", s2)):
        verifie(f"{nom} : pédale sans marche {OB.cassures_pedale(d, ori, prof, cartes)}", not OB.cassures_pedale(d, ori, prof, cartes))
        verifie(f"{nom} : couple sans cassure", not banc.marches(banc.simuler(d, prof, cartes), {"points": list(O.values())}))

    # 4) réglage par objectif : dans les limites, jamais empilé, et chaque objectif fait ce qu'il promet
    r = OB.chercher(ori, ori, prof, cartes, COMPLET)
    verifie(f"les 4 objectifs trouvent un réglage ({list(r['reglages'])})", set(r["reglages"]) == set(OB.OBJECTIFS))
    F, D = {}, {}
    for k, g in r["reglages"].items():
        d = bytearray(ori)
        OB.appliquer(d, ori, prof, cartes, g, r["moteur"], r["R"])
        D[k], F[k] = bytes(d), OB.fiche(k, d, ori, None, prof, cartes)
        p = pts(banc.simuler(D[k], prof, cartes))
        verifie(f"{k} : échappement", all(p[x]["egt_c"] <= max(M["egt_max_c"], O[x]["egt_c"]) + 1 for x in p))
        verifie(f"{k} : lambda", all(p[x]["lambda"] >= min(M["lambda_mini"], O[x]["lambda"] + 0.05) - 0.006 for x in p))
        verifie(f"{k} : turbo", max(x["turbo_mbar"] for x in p.values()) <= max(M["turbo_max_mbar"], r["moteur"]["_turbo_origine"]) + 1)
        verifie(f"{k} : douceur", not OB.cassures_pedale(D[k], ori, prof, cartes))
        e = bytearray(s2)
        OB.appliquer(e, ori, prof, cartes, g, r["moteur"], r["R"])
        e2 = bytearray(e)
        OB.appliquer(e2, ori, prof, cartes, g, r["moteur"], r["R"])
        verifie(f"{k} : jamais deux réglages empilés", e == e2 and all(
            (c.lire(bytes(e)) == c.lire(D[k])).all() for l in r["R"].values() for c in l))
        touche = [i for i in range(0, len(ori), 2) if ori[i:i + 2] != D[k][i:i + 2]]
        permis = [(c.data_offset, c.fin) for l in r["R"].values() for c in l]
        verifie(f"{k} : aucune autre zone touchée", all(any(a_ <= i < b_ for a_, b_ in permis) for i in touche))
    if len(F) == 4:
        ch = lambda k: F[k]["nouveau"]["puissance_ch"]
        verifie("puissance ≥ fiable ≥ éco", ch("puissance") >= ch("fiable") >= ch("eco"))
        verifie("réactif : plus vif à mi-pédale", F["reactif"]["pedale_40"]["nouveau"] > 1.15 * F["reactif"]["pedale_40"]["origine"])
        verifie("éco : ne promet pas de consommation", "ne calcule pas la consommation" in F["eco"]["note"])
    sans = OB.chercher(ori, ori, prof, cartes, {})
    verifie("sans matériel : réglages plus sages", all(g["gt"] <= 0.12 and g["pb"] <= 0.08 for g in sans["reglages"].values()))
    for q, k in (("je veux que ça pousse mais fiable", "fiable"), ("plus vive à chaque appui", "reactif"),
                 ("un stage éco", "eco"), ("le plus de chevaux", "puissance"), ("bonjour", None)):
        verifie(f"compris : {q}", OB.reconnaitre(q) == k)
    print("\n".join("✗ " + x for x in ko) or f"{n} contrôles de réglage : tout est bon")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
