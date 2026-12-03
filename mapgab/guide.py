"""Identification guidée par logs : quand la définition manque, MapGab propose une suite de logs courts et bien
séparés. Chaque étape a sa préparation, ses phases chronométrées, ses paramètres présélectionnés, et des critères
mesurés pendant l'enregistrement : le log s'arrête tout seul dès qu'il contient ce qu'il faut (ou au temps maxi),
puis l'analyse identifie les cartes et les ajoute au profil. Ce sont ces cartes, confirmées par un log réel,
qui permettent ensuite d'appliquer un stage en sécurité."""
import threading
import time

# Étapes À L'ARRÊT (point mort, frein à main) : faites d'abord. Elles couvrent ce qui ne dépend pas de la charge.
# Les étapes EN ROULANT ne restent à faire que pour les cartes que l'arrêt n'a pas pu confirmer.
SECURITE_ARRET = ("Point mort, frein à main serré, moteur chaud, voiture dehors ou bien ventilée. "
                  "Ne tiens jamais un régime élevé plus de 10 secondes à vide.")
ETAPES_ARRET = [
    {"numero": 101, "code": "A1", "groupe": "arret", "titre": "À l'arrêt : demande conducteur", "roles": ["demande_conducteur"],
     "remplace": 1,
     "pourquoi": "La demande conducteur dépend surtout de la pédale et du régime, pas de la charge : à vide, des coups de "
                 "pédale tenus en balaient une bonne partie. Si MapGab la reconnaît avec certitude, le log 1 en roulant devient inutile.",
     "signaux": ["regime", "pedale", "couple_dem"], "cles": ["couple_dem", "regime", "pedale"],
     "preparation": SECURITE_ARRET,
     "phases": [("Ralenti, pied levé", 15),
                ("Pédale tenue à 20 % (le régime se stabilise)", 10), ("Relâche, retour au ralenti", 8),
                ("Pédale tenue à 40 %", 10), ("Relâche, retour au ralenti", 8),
                ("Pédale tenue à 60 % (8 s maxi)", 8), ("Relâche, retour au ralenti", 8),
                ("Coup de pédale bref à 80 % (5 s maxi), puis relâche", 5), ("Ralenti", 8)],
     "criteres": {"duree": 70, "regime_max": 2500, "paliers_pedale": [(15, 25), (35, 45), (55, 65)], "points_palier": 8},
     "duree_max": 180},
    {"numero": 105, "code": "A2", "groupe": "arret", "titre": "À l'arrêt : pression de rail (bas de carte)", "roles": ["consigne_rail"],
     "remplace": 5,
     "pourquoi": "Au ralenti et en montées de régime à vide, la consigne de rail se lit sur les faibles débits. Si cela suffit "
                 "à la reconnaître avec certitude, le log 5 en roulant devient inutile.",
     "signaux": ["regime", "quantite", "rail_cons", "rail_mes"], "cles": ["rail_cons", "regime"],
     "preparation": SECURITE_ARRET,
     "phases": [("Ralenti, pied levé", 20), ("Monte doucement de 1000 à 3000 tr/min", 20),
                ("Tiens 2000 tr/min", 10), ("Tiens 3000 tr/min (10 s maxi)", 10), ("Relâche, ralenti", 10),
                ("Deux coups de pédale francs et brefs, puis ralenti", 15)],
     "criteres": {"duree": 60, "regime_max": 2800, "points_ralenti": 20},
     "duree_max": 180},
]

ETAPES_ROUTE = [
    {"numero": 1, "titre": "Demande conducteur", "roles": ["demande_conducteur"],
     "pourquoi": "La carte qui transforme la pédale en couple demandé. Base de tout stage : sans elle, rien n'est modifiable.",
     "signaux": ["regime", "pedale", "couple_dem"], "cles": ["couple_dem", "regime", "pedale"],
     "preparation": "Moteur chaud (90 °C), route fermée ou circuit, 3e engagée.",
     "phases": [("Rouler en 3e vers 1200 tr/min, pédale relâchée", 15),
                ("Pédale tenue fixe à 20 % : laisse monter de 1200 à 3500 tr/min", 30),
                ("Pédale tenue fixe à 40 %, de 1200 à 3500 tr/min", 30),
                ("Pédale tenue fixe à 60 %, de 1200 à 3500 tr/min", 30),
                ("Pédale tenue fixe à 80 %, de 1200 à 3500 tr/min", 30)],
     "criteres": {"duree": 110, "regime_max": 3200, "paliers_pedale": [(15, 25), (35, 45), (55, 65), (75, 85)], "points_palier": 15},
     "duree_max": 300},
    {"numero": 2, "titre": "Pleine charge : limiteurs de couple et de fumée", "roles": ["limiteur_couple", "limiteur_fumee"],
     "pourquoi": "Les plafonds qui protègent le moteur et l'embrayage. Un stage ne les relève qu'une fois identifiés avec certitude.",
     "signaux": ["regime", "pedale", "quantite_dem", "couple_dem", "air_mes"], "cles": ["regime", "pedale", "quantite_dem", "air_mes"],
     "preparation": "Moteur chaud, route fermée ou circuit. 3e puis 4e.",
     "phases": [("En 3e à 1300 tr/min : pied au plancher jusqu'à 4500 tr/min", 15),
                ("Relâche, redescends à 1300 tr/min", 20),
                ("Pied au plancher de nouveau, 1300 → 4500 tr/min", 15),
                ("Relâche, passe la 4e, redescends à 1300 tr/min", 25),
                ("En 4e : pied au plancher 1300 → 4500 tr/min", 20)],
     "criteres": {"duree": 60, "regime_max": 4000, "points_plancher": 40},
     "duree_max": 240},
    {"numero": 3, "titre": "Conversion couple → quantité", "roles": ["couple_vers_quantite"],
     "pourquoi": "Relie le couple demandé au gazole injecté. Indispensable pour que le couple ajouté devienne du débit maîtrisé.",
     "signaux": ["regime", "pedale", "couple_dem", "quantite_dem"], "cles": ["couple_dem", "quantite_dem", "regime", "pedale"],
     "preparation": "Moteur chaud, circulation fluide, 3e ou 4e.",
     "phases": [("Accélérations douces et reprises, pédale entre 10 et 30 %", 60),
                ("Pédale entre 30 et 50 %, régime 1500 à 3000 tr/min", 60),
                ("Pédale entre 50 et 70 %, régime 2000 à 3500 tr/min", 60)],
     "criteres": {"duree": 150, "regime_max": 3000, "paliers_pedale": [(10, 20), (20, 30), (30, 40), (40, 50), (50, 70)],
                  "points_palier": 12},
     "duree_max": 300},
    {"numero": 4, "titre": "Turbo : consigne et pression maxi", "roles": ["consigne_turbo", "turbo_max"],
     "pourquoi": "La pression de suralimentation demandée et son plafond. On ne relève le turbo que sur ces cartes-là.",
     "signaux": ["regime", "quantite", "turbo_cons", "turbo_mes", "patm"], "cles": ["turbo_cons", "regime"],
     "preparation": "Moteur chaud, route fermée ou circuit, 3e.",
     "phases": [("Accélération à mi-pédale de 1300 à 3500 tr/min", 20),
                ("Régime stabilisé vers 2000 tr/min, pédale fixe", 20),
                ("Pied au plancher de 1300 à 4500 tr/min", 15),
                ("Régime stabilisé vers 3000 tr/min, pédale fixe", 20),
                ("Pied au plancher de nouveau, 1300 → 4500 tr/min", 15)],
     "criteres": {"duree": 80, "regime_max": 4000, "points_plancher": 20, "paliers_pedale": [(35, 65)], "points_palier": 25},
     "duree_max": 240},
    {"numero": 5, "titre": "Pression de rail", "roles": ["consigne_rail"],
     "pourquoi": "La pression d'injection demandée. Elle se relève en dernier, et seulement si la pompe suit (contrôlé par log).",
     "signaux": ["regime", "quantite", "rail_cons", "rail_mes"], "cles": ["rail_cons", "regime"],
     "preparation": "Moteur chaud. Commence à l'arrêt, au ralenti.",
     "phases": [("Ralenti, sans toucher à la pédale", 20),
                ("Accélérations progressives en 3e jusqu'à 3500 tr/min", 40),
                ("Pied au plancher de 1300 à 4500 tr/min", 15)],
     "criteres": {"duree": 70, "regime_max": 4000, "points_ralenti": 20, "points_plancher": 15},
     "duree_max": 240},
]

for _e in ETAPES_ROUTE:
    _e.setdefault("groupe", "route")
    _e.setdefault("code", f"R{_e['numero']}")
ETAPES = ETAPES_ARRET + ETAPES_ROUTE

SUIVI = {"actif": False}            # étape en cours d'enregistrement (lu par l'interface)
_verrou = threading.Lock()


def etape(numero):
    return next((e for e in ETAPES if e["numero"] == int(numero)), None)


def duree_prevue(e):
    return sum(d for _, d in e["phases"])


def _valeurs(points, cid):
    return [v[cid] for _, v in points if isinstance(v.get(cid), (int, float))]


def evaluer(e, points, ids, t0):
    """Critères d'arrêt mesurés sur les points enregistrés. ids : {signal: id du canal}."""
    c = e["criteres"]
    duree = (points[-1][0] - t0) if points else 0
    reg = _valeurs(points, ids["regime"]) if "regime" in ids else []
    ped = _valeurs(points, ids["pedale"]) if "pedale" in ids else []
    if ped and max(ped) <= 1.5:                               # pédale en 0-1 : en %
        ped = [p * 100 for p in ped]
    lignes = [{"nom": f"Durée ≥ {c['duree']} s", "ok": duree >= c["duree"], "valeur": f"{int(duree)} s"}]
    if "regime_max" in c:
        m = max(reg) if reg else 0
        lignes.append({"nom": f"Régime atteint ≥ {c['regime_max']} tr/min", "ok": m >= c["regime_max"],
                       "valeur": f"{int(m)} tr/min" if reg else "régime non lu"})
    if ped:
        if "paliers_pedale" in c:
            for a, b in c["paliers_pedale"]:
                n = sum(1 for p in ped if a <= p <= b)
                lignes.append({"nom": f"Pédale tenue entre {a} et {b} %", "ok": n >= c["points_palier"],
                               "valeur": f"{n}/{c['points_palier']} mesures"})
        if "points_plancher" in c:
            n = sum(1 for p in ped if p >= 90)
            lignes.append({"nom": "Pied au plancher (≥ 90 %)", "ok": n >= c["points_plancher"],
                           "valeur": f"{n}/{c['points_plancher']} mesures"})
    elif any(k in c for k in ("paliers_pedale", "points_plancher")):
        lignes.append({"nom": "Pédale (non disponible sur cette connexion)", "ok": True, "valeur": "ignoré"})
    if "points_ralenti" in c:
        n = sum(1 for r in reg if 0 < r < 1000)
        lignes.append({"nom": "Ralenti enregistré", "ok": n >= c["points_ralenti"], "valeur": f"{n}/{c['points_ralenti']} mesures"})
    return duree, lignes


def phase_courante(e, duree):
    t = 0
    for k, (texte, d) in enumerate(e["phases"]):
        if duree < t + d:
            return k, texte, int(t + d - duree)
        t += d
    return len(e["phases"]) - 1, "Termine ce qui manque (voir les critères), le log s'arrêtera tout seul", 0


def surveiller(diag, e, ids, annoncer, log):
    """Pendant l'enregistrement : annonce chaque phase, vérifie les critères, arrête le log quand tout est bon
    (ou au temps maxi). L'arrêt déclenche l'analyse automatique (rappel « après log » du diagnostic)."""
    t0 = time.time()
    with _verrou:
        SUIVI.update(actif=True, numero=e["numero"], code=e.get("code", str(e["numero"])), titre=e["titre"], debut=t0,
                     phase=-1, criteres=[], fin=None)
    derniere_phase = -1
    while diag.fichier is not None and SUIVI.get("actif"):
        pts = [(t, v) for t, v in list(diag.live) if t >= t0]
        duree, lignes = evaluer(e, pts, ids, t0) if pts else (time.time() - t0, [])
        duree = max(duree, time.time() - t0)
        k, texte, reste = phase_courante(e, duree)
        with _verrou:
            SUIVI.update(duree=int(duree), phase=k, consigne=texte, reste_phase=reste, criteres=lignes)
        if k != derniere_phase:
            derniere_phase = k
            annoncer(f"Phase {k + 1} : {texte}")
        if lignes and all(l["ok"] for l in lignes):
            log(f"Identification {e.get('code')} : toutes les mesures utiles sont enregistrées, arrêt automatique du log", "ok")
            annoncer("C'est bon, tu peux relâcher. Analyse en cours.")
            with _verrou:
                SUIVI.update(fin="complet")
            diag.arreter_log()
            break
        if duree >= e["duree_max"]:
            manque = [l["nom"] for l in lignes if not l["ok"]]
            log(f"Identification {e.get('code')} : temps maxi atteint, log arrêté. Manquait : {', '.join(manque) or 'rien'}",
                "attention")
            annoncer("Temps maximum atteint, log arrêté.")
            with _verrou:
                SUIVI.update(fin="temps_maxi", manque=manque)
            diag.arreter_log()
            break
        time.sleep(1)
    with _verrou:
        SUIVI["actif"] = False
