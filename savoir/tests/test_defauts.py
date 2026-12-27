"""Examen de la base de codes défaut multimarque : python savoir/tests/test_defauts.py"""
import json
import re
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
from mapgab.diag.defauts import BaseDefauts, CODE, GROUPES, groupe, regrouper  # noqa: E402

ATTENDU = {"P0008": "calage", "P0006": "signal bas", "P0547": "banc 2", "P0534": "perte de fluide", "P0299": "manque de pression", "P0087": "trop basse", "P0401": "insuffisant",
           "P2463": "suies", "P242F": "cendres", "P20EE": "SCR", "P203F": "AdBlue", "P0420": "catalyseur", "P0AA6": "isolement", "C0034": "avant droit",
           "C0031": "avant gauche", "U0100": "calculateur moteur", "U0121": "ABS", "B0001": "airbag", "P0741": "convertisseur", "P0562": "basse"}


def main():
    b, ko, n = BaseDefauts(), [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)
    verifie("9 000 codes génériques au moins", len(b.codes) >= 9000)
    verifie("1 500 codes constructeur au moins", b.nombre()["constructeur"] >= 1500)
    for c, mot in ATTENDU.items():
        f = b.fiche(c)
        verifie(f"{c} : {mot}", mot.lower() in f["libelle"].lower() and f["niveau"] == "sure")
    anciens = b.d["codes"]
    verifie("aucun ancien code perdu", all(c in b.codes for c in anciens))
    # toutes les fiches, sans exception
    vides, anglais, casse, sans = [], [], [], []
    mots_en = re.compile(r"\b(the|sensor|circuit low|high|pressure|valve|control|performance/|open|stuck|with|engine|temperature|switch|module of)\b", re.I)
    for c in b.codes:
        f = b.fiche(c)
        if not CODE.match(c) or len(f["libelle"]) < 8:
            vides.append(c)
        if mots_en.search(f["libelle"].replace("dump valve", "")):
            anglais.append(c)
        if re.search(r"undefined|None|\bnull\b|  |« »", json.dumps(f, ensure_ascii=False)):
            casse.append(c)
        if not f["travaux"] or not (f["causes"] or f["causes_classees"]):
            sans.append(c)
    verifie(f"libellés tous remplis {vides[:4]}", not vides)
    verifie(f"libellés tous en français {anglais[:6]}", not anglais)
    verifie(f"fiches bien formées {casse[:6]}", not casse)
    verifie(f"causes et contrôles sur toutes les fiches {sans[:6]}", not sans)
    # sécurité
    for c in ("B0001", "P0AA6", "P0A80", "B0070"):
        f = b.fiche(c)
        verifie(f"{c} : danger annoncé, pas de réparation maison", f["gravite"] and not f["faisable"] and f["difficulte"] == "atelier équipé"
                and not any(re.search(r"^(mesurer|contrôler le faisceau)", t, re.I) for t in f["travaux"]))
    interdits = [t for v in b.comp.values() for t in v.get("travaux", []) + v.get("causes", []) if re.search(r"désactiv\w+ (le |la |l')?(fap|egr|adblue)|supprim\w+ (le |la |l')?(fap|egr|adblue)", t, re.I)]
    verifie(f"aucun conseil de suppression antipollution {interdits[:2]}", not interdits)
    # marques
    verifie("P1557 : connu chez Audi, jamais présenté comme sûr", b.fiche("P1557", "Audi")["niveau"] == "probable")
    verifie("P1557 sans marque : non inventé", b.fiche("P1557")["niveau"] == "inconnu" and "marque" in b.fiche("P1557")["avertissement"])
    verifie("P1557 chez Renault : pas le sens d'Audi", b.fiche("P1557", "Renault")["niveau"] == "inconnu")
    verifie("P1435 chez Peugeot : additif de FAP", "Additif" in b.fiche("P1435", "Peugeot")["libelle"])
    verifie("remarque Alfa seulement sur une Alfa", "note_vehicule" in b.fiche("P0401", "Alfa-Romeo") and "note_vehicule" not in b.fiche("P0401", "Renault"))
    for m, g in (("Mercedes-Benz", "MERCEDES"), ("Alfa-Romeo", "FIAT"), ("Skoda", "VAG"), ("Citroën", "PSA"), ("Dacia", "RENAULT"), ("Land-Rover", "JAGUAR"), ("inconnue", ""), ("", "")):
        verifie(f"marque {m}", groupe(m) == g)
    # chaque code de marque traduit : définition, causes, contrôles / réparation ; presque jamais « défaut moteur générique »
    fm = [(g, c, b.fiche(c, g)) for g, v in b.m.items() for c, x in v.items() if x[0]]
    incomplets = [(g, c) for g, c, f in fm if not (f["travaux"] and f["causes"] and f["role"])]
    vagues = [(g, c) for g, c, f in fm if f["composant"] == "GEN"]
    verifie(f"codes de marque complets {incomplets[:4]}", not incomplets)
    verifie(f"réparations de marque précises ({len(vagues)} vagues)", len(vagues) <= 0.02 * len(fm))
    mal = [(g, c, f["libelle"]) for g, c, f in fm if re.search(r"^(De|À|Et|Vers) |absence de \d", f["libelle"])]
    verifie(f"libellés de marque lisibles {mal[:3]}", not mal)
    verifie("groupes de la base tous connus", set(b.m) <= set(GROUPES))
    # lecture
    verifie("précision du sous-code", "masse" in b.fiche("P0171-11")["precision"])
    verifie("code illisible refusé", b.fiche("P4999X")["niveau"] == "inconnu" and b.fiche("")["niveau"] == "inconnu")
    verifie("recherche par mots", any(x["code"] == "P2452" for x in b.chercher("capteur pression fap")))
    verifie("recherche sans accent", bool(b.chercher("prechauffage cylindre 2")))
    verifie("recherche vide", b.chercher("") == [])
    r = regrouper([{"code": "P0299", "statut": "mémorisé", "source": "OBD"}, {"code": "P0299", "statut": "en attente", "source": "OBD"}])
    verifie("même code lu deux fois : une ligne", len(r) == 1 and r[0]["statut"] == "mémorisé, en attente")
    verifie("plusieurs codes : la batterie d'abord", "P0562" in b.ensemble(["P0299", "P0562", "U0121"]))
    verifie("un seul code : pas de conseil", b.ensemble(["P0299"]) == "")
    r = b.chercher("P1999 P2463", "Renault")[0]
    verifie("code inconnu seul : piste large, jamais une définition", b.chercher("P1481", "Renault")[0]["piste"]["fiabilite"] == "faible" and b.chercher("P1481", "Renault")[0]["niveau"] == "inconnu")
    verifie("famille différente : pas de faux lien", r["piste"]["fiabilite"] == "faible")
    r = b.chercher("P1481 P2463", "Renault")[0]
    verifie("code FAP générique présent : bonne piste", r["piste"]["fiabilite"] == "bonne" and "P2463" in r["piste"]["texte"] and r["niveau"] == "inconnu")
    r = b.chercher("P1481 filtre à particules", "Fiat")[0]
    verifie("libellé donné : fiche générique du FAP", r["piste"]["fiabilite"] == "bonne" and any("FAP" in t for t in r["piste"]["travaux"]))
    verifie("code connu ou générique : pas de piste", "piste" not in b.chercher("P0299")[0] and "piste" not in b.chercher("P1557", "Audi")[0])
    verifie("toutes les pistes se construisent", all(b.piste(b.fiche(f"P1{x}{y}F"), [], "", e) for x in "0123456789" for y in "0123456789" for e in (True, False)))
    verifie("essence : pas de gazole", "gazole" not in json.dumps(b.fiche("P0087", "", True), ensure_ascii=False))
    # recherche Internet (simulée) et mémoire
    import tempfile
    from mapgab.diag import codes_web as CW
    from mapgab.diag import anglais as ANG

    class Web:
        def __init__(self, r, pages=None):
            self.r, self.pages, self.n = r, pages or {}, 0

        def rechercher(self, q, n=8):
            self.n += 1
            return self.r

        def lire_page(self, u, a=0, b=0):
            return (self.pages[u] if isinstance(self.pages[u], dict) else {"texte": self.pages[u]}) if u in self.pages else {"erreur": "x"}
    forum = [{"titre": "Défaut 407", "url": "https://forum-peugeot.exemple/a", "extrait": "Peugeot 407 HDi. P1351 : circuit relais pré-postchauffage P1598 : autre"},
             {"titre": "Voyant 407", "url": "https://autre-forum.exemple/b", "extrait": "Peugeot 407, P1351 : relais de préchauffage, circuit ouvert"},
             {"titre": "P1351", "url": "https://carverif.fr/p1351", "extrait": "Peugeot P1351 : circuit climatisation, capteur"}]
    with tempfile.TemporaryDirectory() as tmp:
        CW.MEMOIRE = Path(tmp) / "m.json"
        w = Web(forum)
        r = CW.chercher("P1351", "Peugeot", "407", w)
        verifie("Internet : deux pages d'accord = recoupé", r["etat"] == "trouve" and r["fiabilite"] == "recoupe" and r["systeme"] == "GLOW")
        verifie("site dictionnaire ignoré", not any("carverif" in x["site"] for x in r["sites"]))
        k = w.n
        verifie("deuxième fois : mémoire, aucune recherche", CW.chercher("P1351", "Peugeot", "407", w)["etat"] == "memoire" and w.n == k)
        f = CW.completer(b.fiche("P1351", "Peugeot"), b, "Peugeot", "407")
        verifie("fiche : libellé d'Internet, contrôles génériques", f["niveau"] == "internet" and any("bougie" in t.lower() for t in f["travaux"] + f["causes"]))
        verifie("autre modèle : signalé", "autre modèle" in CW.completer(b.fiche("P1351", "Peugeot"), b, "Peugeot", "206")["avertissement"])
        verifie("autre marque : non réutilisé", CW.souvenir("P1351", "Renault", "") is None)
        verifie("code générique : Internet ne change rien", CW.completer(b.fiche("P0299"), b, "Peugeot")["niveau"] == "sure")
        CW.noter("P1351", "Peugeot", "407", "faux")
        verifie("« c'est faux » : oublié", CW.completer(b.fiche("P1351", "Peugeot"), b, "Peugeot", "407")["niveau"] != "internet")
        r = CW.chercher("P1481", "Renault", "Clio", Web([{**forum[0], "extrait": "Renault Clio P1481 : filtre à particules colmaté"}, {**forum[1], "extrait": "Renault P1481 : injecteur cylindre 2"}]))
        verifie("pages en désaccord : dit, pas tranché", r["fiabilite"] == "faible" and "pas d'accord" in CW.completer(b.fiche("P1481", "Renault"), b, "Renault", "Clio")["avertissement"])
        verifie("une seule page : à confirmer", CW.chercher("P1482", "Renault", "Clio", Web([{**forum[0], "extrait": "Renault Clio P1482 : vanne EGR bloquée"}]))["fiabilite"] == "seule")
        verifie("autre marque dans la page : ignorée", CW.chercher("P1483", "Renault", "", Web([{"titre": "BMW", "url": "https://bmw.exemple/x", "extrait": "BMW P1483 : ventilateur"}]))["etat"] == "rien")
        verifie("question de forum : pas un libellé", CW.chercher("P1484", "Renault", "", Web([{"titre": "Renault", "url": "https://r.exemple/x", "extrait": "Renault P1484, bonjour je cherche le capteur merci"}]))["etat"] == "rien")
        verifie("pas d'Internet : rien n'est mémorisé", CW.chercher("P1485", "Renault", "", Web({"erreur": "x"}))["etat"] == "hors_ligne" and CW.souvenir("P1485", "Renault") is None)
        verifie("marque inconnue : pas de recherche", CW.chercher("P1481", "", "", Web(forum))["etat"] == "marque")
        r = CW.chercher("P1486", "Renault", "", Web([{"titre": "Renault", "url": "https://r.exemple/y", "extrait": "codes"}], {"https://r.exemple/y": "Clio\nP1486 : pression différentielle filtre à particules\nP1487 : autre"}))
        aud = [{"titre": "Audi", "url": f"https://a{i}.exemple/x", "extrait": "Audi A3 P1557 : " + t} for i, t in enumerate(("pression de suralimentation dépassée", "pression turbo trop haute"))]
        CW.chercher("P1557", "Audi", "A3", Web(aud))
        verifie("définition de la base recoupée par Internet", "d'accord" in CW.completer(b.fiche("P1557", "Audi"), b, "Audi", "A3")["avertissement"])
        CW.chercher("P1557", "Audi", "A4", Web([{**x, "extrait": "Audi A4 P1557 : vanne EGR bloquée"} for x in aud]))
        verifie("Internet contredit la base : alerte", "autre chose" in CW.completer(b.fiche("P1557", "Audi"), b, "Audi", "A4")["avertissement"])
        r2 = CW.chercher("P1361", "Peugeot", "407", Web([
            {"titre": "Code P1361 Peugeot : causes et solutions", "url": "https://a.exemple/1", "extrait": "Le code P1361 est un code constructeur (Peugeot/Citroën) qui concerne le circuit de pré-postchauffage."},
            {"titre": "Code Défaut P1361 Peugeot : Relais Préchauffage — Solutions", "url": "https://b.exemple/2", "extrait": "Comment faire ?"},
            {"titre": "P1361 Peugeot : signification", "url": "https://c.exemple/3", "extrait": "P1361 Peugeot signale un défaut du circuit de pré/postchauffage. Découvrez les causes."}]))
        verifie("définition écrite dans une phrase ou un titre", r2["fiabilite"] == "recoupe" and r2["systeme"] == "GLOW" and len(r2["sites"]) == 3)
        verifie("phrase sur un autre code, négation ou message de forum : écartés", not any(CW._libelles("P1361", t) for t in (
            "Le P1361 est différent du P0380 qui concerne les bougies de préchauffage", "Le code P1361 ne concerne pas le turbo mais les bougies",
            "Bonjour, mon P1361 concerne le turbo", "Le code P1361 indique que la voiture passe en mode dégradé.")))
        ic, cd = "https://www.icarsoft-france.fr/pages/code-defaut/code-defaut-", "https://www.cardiag.me/obd2-fr/"
        pg = {ic + "peugeot-p1363": "Code défaut P1363 Peugeot\nQu'est-ce que le code P1363 sur une Peugeot ?\nLe code P1363 est un code constructeur PSA dont la définition officielle est « Relais de pré/post-chauffage — circuit défaillant ». Sur une Peugeot…",
              ic + "alfa-romeo-p1336": "Sur une Alfa Romeo, le code P1336 signifie « Contrôle du couple moteur — valeur peu plausible (niveau 1) ». Les calculateurs…",
              ic + "alfa-romeo-p1300": "Chez Alfa Romeo, le code P1300 est défini comme « Capteur position vilebrequin — signal peu plausible ». Le capteur…",
              cd + "p1300-alfa-romeo/": "Accueil\nP1300 Alfa-Romeo : Capteur de position du vilebrequin - signal peu plausible\nCe code s'affiche ?"}
        muet = Web({"erreur": "aucun moteur"}, pg)
        r3, r4, r5 = CW.chercher("P1363", "PSA", "407 2.0 HDi", muet), CW.chercher("P1300", "FIAT", "GT", muet), CW.chercher("P1336", "FIAT", "GT", muet)
        verifie("moteurs de recherche muets : pages directes lues", r3["etat"] == "trouve" and r3["systeme"] == "GLOW" and r3["fiabilite"] == "seule" and "chauffage" in r3["libelle"])
        verifie("deux sites directs d'accord", r4["fiabilite"] == "recoupe" and r4["systeme"] == "CRANK" and len(r4["sites"]) == 2)
        verifie("définition exacte sans système connu : gardée", r5["fiabilite"] == "seule" and "couple" in r5["libelle"])
        fi = CW.completer(b.fiche("P1336", "FIAT"), b, "FIAT", "GT")
        verifie("fiche complète avec une définition sans système", "couple" in fi["libelle"])
        verifie("rien ne répond : hors ligne, rien de mémorisé", CW.chercher("P1398", "PSA", "407", Web({"erreur": "x"}))["etat"] == "hors_ligne" and CW.souvenir("P1398", "PSA", "407") is None)
        # pages réelles qui se contredisent ou disent la même chose avec d'autres mots
        vrai = lambda c, a, ta, d, m="alfa-romeo": Web({"erreur": "x"}, {ic + f"{m}-{c.lower()}": {"titre": ta, "texte": a}, cd + f"{c.lower()}-{m}/": f"{c} {m.title()} : {d}"})
        r6 = CW.chercher("P1642", "RENAULT", "", vrai("P1642", "Le calculateur signale une anomalie sur le circuit primaire de commande de la pompe à carburant.\nLe code P1642 est un code constructeur enregistré par le calculateur d'injection.",
                         "Code Défaut P1642 Renault : Pompe à Carburant — Solutions", "Relais de thermoplongeur n° 1, défaut du circuit", "renault"))
        verifie("deux sites qui se contredisent : les deux gardés", r6["fiabilite"] == "faible" and len(r6["sites"]) == 2 and any("Pompe" in x for x in [r6["libelle"], *r6["autres"]]) and any("hermoplongeur" in x for x in [r6["libelle"], *r6["autres"]]))
        verifie("contradiction affichée sur la fiche", "Pompe" in (t := CW.completer(b.fiche("P1642", "RENAULT"), b, "RENAULT", "")["libelle"]) and "hermoplongeur" in t)
        r7 = CW.chercher("P1320", "FIAT", "", vrai("P1320", "Sur une Alfa Romeo, le code P1320 signifie « Boîtier MultiAir — non programmé ». Le système…", "", "Boîtier électronique du système de levée variable des soupapes - non programmé(e)"))
        r8 = CW.chercher("P1481", "FIAT", "", vrai("P1481", "Chez Alfa Romeo, le code P1481 porte la définition constructeur « Motoventilateur de refroidissement — panne de signal ». Le", "", "Motoventilateur de refroidissement - panne de signal"))
        r9 = CW.chercher("P1605", "FIAT", "", vrai("P1605", "Chez Alfa Romeo, le code P1605 signifie « Calculateur moteur — erreur interne ».", "", "Capteur de pluie - signal absent"))
        verifie("même sens avec d'autres mots : d'accord", r7["fiabilite"] == r8["fiabilite"] == "recoupe")
        verifie("deux définitions sans rapport : jamais « d'accord »", r9["fiabilite"] == "faible")
        # listes en anglais : définition rendue en français, origine gardée
        op = CW.LISTE.format(m="opel")
        lst = "DTC\n P1125 Turbocharger (TC) wastegate regulating valve - circuit malfunction \n P1130 Heated oxygen sensor (HO2S) 1,bank 1 - malfunction\n P1622 Fuel pump relay"
        CW._pages.clear()
        s1 = CW.chercher("P1125", "OPEL", "", Web({"erreur": "x"}, {op: lst}))
        verifie("liste Opel lue et traduite", s1["systeme"] == "TURBO" and "turbo" in s1["libelle"].lower() and s1["origine"].startswith("Turbocharger") and s1["fiabilite"] == "seule")
        verifie("code absent de la liste : dit comme tel", ["gerritspeek.nl", "code absent de la liste"] in CW.chercher("P1999", "OPEL", "", Web({"erreur": "x"}, {op: lst}))["interroges"])
        verifie("adresse Ross-Tech calculée", CW._ross_tech("P1557").endswith("/17965/P1557/005463") and CW._ross_tech("P3081").endswith("/19537/P3081/012417"))
        CW._pages.clear()
        s2 = CW.chercher("P1300", "FIAT", "GT", Web({"erreur": "x"}, {cd + "p1300-alfa-romeo/": "P1300 Alfa-Romeo : Capteur de position du vilebrequin - signal peu plausible", CW.LISTE.format(m="fiat"): " P1300 Crankshaft position sensor \n P1301 Classification injector"}))
        verifie("anglais et français d'accord : libellé français gardé", s2["fiabilite"] == "recoupe" and s2["libelle"].startswith("Capteur de position du vilebrequin"))
        # deux définitions : chacune ses contrôles, et l'utilisateur choisit
        fi = CW.completer(b.fiche("P1642", "RENAULT"), b, "RENAULT", "")
        verifie("deux définitions : contrôles propres à chacune", len(fi["choix"]) == 2 and all(c["travaux"] and c["sites"] for c in fi["choix"]) and fi["choix"][0]["travaux"] != fi["choix"][1]["travaux"] and "piste" not in fi)
        verifie("confirmer sans dire laquelle : refusé", CW.noter("P1642", "RENAULT", "", "juste") is False and CW.souvenir("P1642", "RENAULT", "")["fiabilite"] == "faible")
        th = next(c["libelle"] for c in fi["choix"] if "hermoplongeur" in c["libelle"])
        CW.noter("P1642", "RENAULT", "", "juste", th)
        fi = CW.completer(b.fiche("P1642", "RENAULT"), b, "RENAULT", "")
        verifie("« C'est celle-ci » : la bonne est gardée", fi["libelle"] == th and "confirmée" in fi["avertissement"] and not fi.get("choix"))
        verifie("mots anglais inconnus : jamais de traduction inventée", "zorglub" not in ANG.francais("Zorglub injector malfunction")[0].lower() and ANG.francais("Zorglub injector malfunction")[1] == "INJ")
        # listes par marque gardées sur le PC : réponse immédiate, sans Internet
        from mapgab.diag import listes as LI
        LI._echecs.clear()
        bourre = "\n".join(f" P14{i:02d} Capteur de test {i} - panne du circuit" for i in range(8))
        web = Web({"erreur": "x"}, {LI.CARDIAG.format(m="renault"): " P1641 Relais de chauffage - panne\n P1525 Régulateur de vitesse - panne de bus de données CAN\n" + bourre,
                                    LI.CARDIAG.format(m="volkswagen"): " P1545 Commande de papillon (J338) - dysfonctionnement\n P1137 Swirl Control Valve Control Position Sensor Circuit\n P1138 Réservé par document\n" + bourre,
                                    LI.GERRIT.format(m="opel"): " P1125 Turbocharger (TC) wastegate regulating valve - circuit malfunction\n" + "\n".join(f" P15{i:02d} Fuel pump relay" for i in range(9)),
                                    LI.CARDIAG.format(m="alfa-romeo"): " P1301 Calculateur de gestion moteur - erreur de programmation\n" + bourre, LI.CARDIAG.format(m="fiat"): " P1301 Injecteur 1 - panne\n" + bourre,
                                    LI.FORUM: "Peugeot / Citroën P1657 Sortie filaire « état moteur tournant » : circuit ouvert\n" + "\n".join(f"Peugeot / Citroën P16{i:02d} Capteur de test" for i in range(9))})
        lues = LI.prendre(["RENAULT", "VAG", "OPEL", "FIAT", "PSA"], web, pause=0)
        verifie("listes lues et enregistrées, une page par marque", lues == 6 and LI.chemin().exists() and LI.prets("RENAULT") == {"cardiag.me"})
        av = web.n
        f1 = CW.completer(b.fiche("P1525", "Renault"), b, "Renault", "Clio 3")
        verifie("définition immédiate sans Internet", "vitesse" in f1["libelle"] and web.n == av and f1["travaux"])
        verifie("la marque précise passe avant ses cousines", "programmation" in LI.definitions("P1301", "FIAT", "FIAT", "GT 1.9 JTDm")[0]["definition"] and "Injecteur" in LI.definitions("P1301", "FIAT", "FIAT", "Punto")[0]["definition"])
        x = LI.definitions("P1137", "VAG")[0]
        verifie("libellé anglais d'un site français : rendu en français", x["origine"].startswith("Swirl") and x["systeme"] == "SWIRL" and not LI.en_anglais(x["definition"]))
        verifie("lignes sans définition écartées", not LI.definitions("P1138", "VAG"))
        verifie("traduction approximative : seulement en secours", LI.definitions("P1657", "PSA")[0]["definition"].startswith("Sortie filaire"))
        f1 = CW.completer(b.fiche("P1545", "VAG"), b, "VAG", "")
        verifie("deux façons de dire la même chose : pas de fausse alerte", "autre chose" not in f1["avertissement"] and "d'accord" in f1["avertissement"])
        verifie("confirmer une définition locale", CW.noter("P1525", "Renault", "Clio 3", "juste") and "confirmée" in CW.completer(b.fiche("P1525", "Renault"), b, "Renault", "Clio 3")["avertissement"])
        ex = LI.explorer(b, "Renault")
        verifie("codes rangés par famille", ex["total"] >= 10 and sum(x["codes"] for x in ex["familles"]) == ex["total"])
        verifie("début de code et mots", LI.explorer(b, "Renault", q="p15")["codes"][0]["code"] == "P1525" and LI.explorer(b, "", q="pression fap" if False else "sonde lambda")["total"] > 20)
        import time as _t
        t0 = _t.perf_counter()
        for q in ("p", "p0", "p02", "p029", "capteur", "capteur pression"):
            LI.explorer(b, "", q=q)
        verifie("recherche pendant la frappe : moins de 0,1 s par lettre", (_t.perf_counter() - t0) / 6 < 0.1)
        LI.chemin().unlink(); LI._lire()
        CW._ecrire({**CW._lire(), "RENAULT||P1699": {"date": "2026-12-27", "v": 3, "libelle": "Relais X", "systeme": "GEN", "fiabilite": "seule", "sites": []}})
        verifie("ancienne définition non confirmée : montrée et recherchée à nouveau", CW.completer(b.fiche("P1699", "RENAULT"), b, "RENAULT", "")["cherchable"])
        CW.noter("P1699", "RENAULT", "", "juste")
        verifie("définition confirmée : jamais recherchée à nouveau", not CW.completer(b.fiche("P1699", "RENAULT"), b, "RENAULT", "")["cherchable"])
        CW._ecrire({"PSA|407|P1362": {"date": "2099-01-01", "libelle": "", "sites": []}})
        verifie("recherche ratée par une ancienne version : refaite", CW.souvenir("P1362", "Peugeot", "407") is None)
        from mapgab import web as W
        verifie("adresse cachée par Bing retrouvée", W._vraie_adresse("https://www.bing.com/ck/a?!&&p=x&u=a1aHR0cHM6Ly9leGVtcGxlLmZyL3A&ntb=1") == "https://exemple.fr/p")
        verifie("libellé lu dans la page", r["etat"] == "trouve" and r["systeme"] == "DPF")
    print("\n".join("✗ " + x for x in ko) or f"{n} contrôles de la base de codes défaut ({len(b.codes)} génériques) : tout est bon")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
