# Siemens/Continental PCR2.1 (VAG 1.6 et 1.2 TDI common rail, EA189)
## Fichier
- Processeur Infineon TriCore : petit octet d'abord (little endian, Lo-Hi). Vérifié sur une Golf 6 1.6 TDI : 107 cartes sur 107 dans ce sens.
- 2 Mo. Axes en partie partagés (pas collés aux données) : la détection automatique en rate. WinOLS n'y propose souvent aucune carte potentielle (« Potential maps (0) »), ce n'est pas une panne.
- Lecture OBD souvent partielle ou virtuelle : vérifier que la zone de calibration est complète avant d'analyser.
## Cartes à trouver
- Demande conducteur, limiteur de couple, conversion couple ↔ quantité, limiteur de fumée (lambda), consigne et maximum turbo, pression rail, durée d'injection.
- Injecteurs piézo. Checksum corrigé par l'outil d'écriture.
