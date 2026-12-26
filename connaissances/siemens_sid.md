# Siemens/Continental SID (PSA, Ford, Volvo, Jaguar-Land Rover, Renault)
## Qui est qui
- SID801 : anciens 2.0 / 2.2 HDi ; SID201 et SID203 : surtout le 2.7 V6 HDi ; SID803 et SID803A : 2.0 HDi 136 ch (DW10BTED4, codes RHR et RHJ), 407, 307, C4, C5, C8, Focus, Mondeo, Volvo ; SID807 : 1.6 HDi/TDCi récents ; SID301 à 310 : 1.5 dCi ; SID206/208/209 : Ford.
- Une Peugeot 407 2.0 HDi 136 (2005, RHR) a un SID803. Certaines DW10 plus récentes ont un Delphi DCM3.x ou un Bosch EDC17C10.
## Fichier
- SID803 : processeur Freescale MPC555 (PowerPC), gros octet d'abord (big endian). Vérifié sur un SID803A de C4 : 54 cartes sur 54 dans ce sens. Les SID récents sont sur TriCore (petit octet d'abord).
- La mémoire est répartie : flash externe, flash interne du MPC et EEPROM (antidémarrage, codes). Pour remplacer un calculateur, il faut cloner les trois, pas seulement la flash. Lecture par BDM.
- Axes partagés pour une partie des cartes : un driver ECM, un mappack ou un DAMOS est presque obligatoire.
## Logique
- En couple comme un EDC16 : demande conducteur, limiteurs de couple, couple → quantité, limiteur de fumée, consigne turbo, consigne de pression rail, durée d'injection.
## Antidémarrage PSA
- Le calculateur moteur est apparié au BSI (boîtier de l'habitacle) et à la clé par un code. Un calculateur d'occasion doit être vierge, cloné ou réapparié avec le code de la voiture. État lu à la valise : « calculateur reconnu / apparié » = l'antidémarrage n'est pas en cause.
