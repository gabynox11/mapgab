"""Profils de stages (diesel) — repères indicatifs, à adapter au moteur, au matériel et aux logs.
Usage strictement route fermée / circuit. Aucune fonction de suppression FAP/EGR/AdBlue n'est incluse."""

STAGES = {
    "1": {
        "materiel": "Origine. Moteur sain, embrayage en bon état, logs avant/après obligatoires.",
        "cartes": {
            "limiteur_couple": (10, 20), "demande_conducteur": (8, 15), "limiteur_fumee": (10, 18),
            "consigne_turbo": (5, 10), "limiteur_turbo_svbl": (5, 10), "pression_rail": (0, 5),
            "duree_injection": (0, 8), "avance": (0, 1.5),
        },
        "notes": "Diesel ≈ +15–25 % couple. Surveiller EGT (< 750–800 °C soutenu), fumée, pression turbo réelle vs consigne.",
    },
    "2": {
        "materiel": "Échangeur (intercooler) renforcé + ligne libérée (downpipe/inox, FAP et catalyseur conservés) "
                    "obligatoires ; embrayage renforcé conseillé (sinon couple plafonné à la tenue de l'embrayage d'origine).",
        "cartes": {
            "limiteur_couple": (28, 35), "demande_conducteur": (25, 32), "limiteur_fumee": (10, 15),
            "consigne_turbo": (14, 18), "limiteur_turbo_svbl": (12, 15), "pression_rail": (6, 10),
            "duree_injection": (8, 12), "avance": (0.5, 2),
        },
        "notes": "Vrai stage 2 : turbo d'origine poussé à sa limite sûre, ≈ +30–35 % de couple (le stage 1 en donne "
                 "≈ +15–20 %). Logs pied au plancher obligatoires : EGT < 780 °C, turbo réel = consigne, pas de fumée.",
    },
    "3": {
        "materiel": "Turbo hybride/plus gros, injecteurs plus gros, pompe, embrayage + volant renforcés, sonde EGT.",
        "cartes": "Recalibrage complet selon données du matériel (débit injecteurs, champ compresseur). Pas de % génériques.",
        "notes": "Recalibrer durée d'injection et SVBL selon le nouveau matériel ; prévoir banc.",
    },
    "4": {
        "materiel": "Moteur préparé (bielles, pistons, joint de culasse renforcé), gros turbo, refroidissement, boîte adaptée.",
        "cartes": "Calibration sur banc uniquement, dataloggée, cellule par cellule.",
        "notes": "Hors portée d'un ratio automatique : l'outil aide à analyser/logger, pas à générer.",
    },
}


def profil(stage: str) -> dict:
    return STAGES.get(str(stage), {"erreur": "stage inconnu (1 à 4)"})
