# Lire et écrire un calculateur sans risque
## Avant
- Chargeur de maintien branché (tension stable, 13 V environ), chauffage, phares et ventilation coupés, ordinateur sur secteur, mise en veille désactivée. Noter HW, SW et référence.
- Lire deux fois et comparer : deux lectures identiques = lecture saine. Garder l'origine en deux endroits.
## Méthodes
- OBD : par la prise diagnostic, sans démonter. Lecture parfois impossible ou partielle, voire « virtuelle » (VR) : l'outil lit seulement l'identifiant et télécharge un fichier d'origine d'une base de données sur un serveur ; il ne montre pas une éventuelle modification déjà présente.
- Bench : calculateur déposé, branché par son connecteur, sans l'ouvrir. Boot / BDM / JTAG : calculateur ouvert, accès direct à la mémoire ; le plus complet, utile en secours.
## Contrôler le fichier
- Zones pleines de FF : remplissage normal des secteurs vides. Mais si toute la zone de calibration est en FF, la lecture est partielle ou virtuelle : pas de cartes à en tirer.
- 2 Mo mais des cartes manquent : lecture partielle, axes partagés (EDC17, SID, PCR2.1) ou format inconnu. Charger une définition ou passer par ECM / WinOLS.
- Checksum : à corriger avant d'écrire, par WinOLS, ECM ou l'outil d'écriture.
## Après
- Effacer les défauts, contact coupé 1 minute, démarrer, relire les défauts, puis log de contrôle.
