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
        "materiel": "Stage 1 + échangeur (intercooler) renforcé, ligne/downpipe, admission, embrayage renforcé conseillé.",
        "cartes": {
            "limiteur_couple": (20, 30), "demande_conducteur": (15, 25), "limiteur_fumee": (18, 28),
            "consigne_turbo": (8, 15), "limiteur_turbo_svbl": (10, 15), "pression_rail": (3, 8),
            "duree_injection": (5, 12), "avance": (0.5, 2),
        },
        "notes": "Valider débit/pression turbo sur logs ; limites EGT et vitesse turbo prioritaires.",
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
