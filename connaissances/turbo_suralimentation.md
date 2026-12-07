# Turbo : pression MAP, pression absolue, consigne et réglage (fiche de travail)
## Pressions
- Absolue = depuis le vide. Relative = absolue − pression atmosphérique (≈1013 mbar au niveau de la mer, moins en altitude : ≈900 mbar à 1000 m).
- Le capteur MAP / pression de suralimentation (G31 VAG) mesure en ABSOLU, après turbo et échangeur. Les cartes Bosch EDC sont en mbar ABSOLUS (ex. 2300 mbar abs = ≈1,3 bar relatif au niveau de la mer). Un manomètre affiche du RELATIF.
- 1 bar = 1000 mbar = 1000 hPa = 100 kPa = 14,5 psi. Vérifier le facteur de la carte (souvent 1 mbar par unité, parfois 0,1 hPa).
## Cartes en jeu (Bosch EDC)
- Consigne turbo : pression voulue (mbar abs) selon régime et quantité injectée (EDC15) ou couple/quantité (EDC16/17). Souvent plusieurs copies (température, mode, régénération).
- Limiteur de consigne : pression maxi selon régime et pression atmosphérique (protège le turbo en altitude, où il doit tourner plus vite pour la même pression absolue).
- SVBL (single value boost limit) : valeur unique ; au-delà le calculateur coupe (mode dégradé). Doit rester AU-DESSUS de tout ce que la consigne peut demander, avec une marge pour le dépassement passager.
- Pilotage de la géométrie variable / wastegate : carte de base (rapport cyclique N75 ou position d'ailettes selon régime et quantité) + régulateur PID qui corrige l'écart réel/consigne.
- Corrections : température d'air et d'eau, pression atmosphérique.
## Comment ça régule
- Calculateur : consigne → position de base des ailettes/wastegate → mesure MAP → correction PID. Plus de gazole avec la même position = plus d'énergie à l'échappement = plus de pression : la quantité et la consigne turbo vont ensemble.
- Ailettes fermées = boost tôt mais contre-pression et EGT plus élevées ; ouvertes = moins de boost, moins de contre-pression.
## Méthode pour ajuster la consigne (stage 1 diesel)
1. Log d'origine : réel vs consigne, régime, quantité, débit d'air, pression atmosphérique.
2. Augmenter la consigne surtout dans la zone de couple (≈1800–3000 tr/min) : souvent +100 à +250 mbar ; peu ou pas sous 1500 tr/min (fumée, turbo lent) ; REDESCENDRE en haut régime (le turbo s'essouffle, la vitesse de turbine et l'EGT montent).
3. Relever le limiteur de consigne d'autant (pour chaque pression atmosphérique), sinon la nouvelle consigne est rabotée.
4. Placer le SVBL au-dessus de la nouvelle consigne maxi + marge (≈+150 à +200 mbar), sans dépasser ce que le turbo supporte.
5. Adapter la quantité/fumée : plus d'air permet plus de gazole ; sans plus de gazole, plus de pression n'apporte presque rien.
6. Ne toucher au pilotage de base/PID que si le réel ne suit pas ou oscille.
7. Log de contrôle : réel qui suit la consigne (petit retard à la montée, pas de dépassement durable), pas de P0234/P0299, EGT et fumée corrects. Penser à l'altitude.
## Symptômes
- Réel < consigne en charge : fuite, actionneur/N75, ailettes grippées, turbo à bout, consigne trop haute → P0299, perte de puissance.
- Réel > consigne / pics : pilotage trop fermé, ailettes collées, PID → P0234, mode dégradé.
- Oscillations : pilotage de base mal adapté ou PID trop vif.
- Le pression atmosphérique sert de correction : un capteur atmo faux fausse consigne et limiteurs.
