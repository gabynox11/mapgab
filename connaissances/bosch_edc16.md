# Bosch EDC16 (C8/C9/C39 Fiat-Alfa-Lancia-Opel ; C34 PSA/Ford ; U1/U34 VAG ; C31/CP35 BMW…)
## Fichier
- Processeur Freescale MPC5xx (PowerPC) : octets rangés gros octet d'abord (big endian, Hi-Lo). Vérifié sur 5 fichiers réels (EDC16C8, C34, C39) : aucune carte valable dans l'autre sens.
- Taille : 1 ou 2 Mo. Axes collés aux données : [nx][ny][axe X][axe Y][données].
- Checksum : plusieurs blocs ; corrigé par WinOLS, ECM Titanium ou l'outil d'écriture.
## Chaîne de couple
- Demande conducteur → limiteur de couple (régime × pression atmosphérique) → conversion couple → quantité (mg/coup) → limiteur de fumée → durée d'injection (quantité × pression rail), avec avance (SOI), rail et turbo.
- Le limiteur de couple passe AVANT la conversion : monter la pédale sans monter le limiteur ne change rien à fond.
- Si le couple demandé dépasse la fin de l'axe de la conversion couple → quantité, le calculateur prend la dernière valeur : il faut étendre l'axe ou la quantité maxi n'augmente pas.
## Échelles courantes
- Quantité 0,01 mg/coup ; couple 0,1 Nm ; pression turbo 1 mbar ABSOLU ; rail 0,1 bar ; régime 1 tr/min ; pédale 8192 = 100 % (diviser par 81,92).
- Lambda du limiteur de fumée : souvent 1000 = 1,000.
