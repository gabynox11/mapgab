# Éthanol E85 et flex fuel (moteurs essence seulement)
## Carburant à ajouter
- Mélange idéal : 14,7 pour l'essence, 9,86 pour 85 % d'éthanol, 9,0 pour l'éthanol pur. Raisonner en lambda, qui ne change pas avec le carburant.
- Par rapport à l'E10 : 30 % d'éthanol réel +9 %, 50 % +19 %, 70 % +32 %, 85 % +43 %.
- L'E85 vendu en France contient 65 à 75 % d'éthanol l'hiver, 75 à 85 % l'été. Mettre 30 % d'E85 dans un plein d'E10 donne donc environ 28 à 32 % d'éthanol réel.
- Un seul endroit pour ce facteur : la constante (KRKTE), ou les tables de temps d'injection, ou la calibration injecteurs. Jamais deux.
## Démarrage à froid
- L'éthanol s'évapore mal : les ennuis commencent vers 11 °C, et sous 0 °C au-delà de 50 % d'éthanol le démarrage reste difficile.
- Repères pour l'E85 pur, par rapport à la carte essence (total, carburant de base compris) : ×1,5 pour commencer, environ ×2 vers 0 °C, jusqu'à ×3 à −30 °C. Moteur chaud : seulement le carburant de base.
- Exemple publié sur Siemens MS43, démarrage franc constaté à 0 °C : ip_ti_cst ×2 de −30 à 0 °C puis ×1,5 à ×1,35 ; ip_tipr_cst ×2,5 à 0 °C, ×2 à 10 °C, ×1,5 à 30 °C ; ip_ti_cast ×1,5 à froid.
- Méthode : finir d'abord la richesse moteur chaud, laisser refroidir toute une nuit, essayer, puis corriger de 10 % à la fois. La sonde ne sert à rien pendant le démarreur (elle lit toujours pauvre).
- Démarreur long ou moteur qui broute : trop pauvre. Bougies noyées, odeur d'essence, fumée noire : trop riche.
## Allumage
- Moteur atmosphérique à pleine charge, étude du MIT (compression 11) : de 10 à 30 % d'éthanol, le cliquetis recule d'environ 5° par tranche de 10 % ; au-delà de 30 %, seulement 1 à 2°, et le cliquetis ne limite plus.
- À charge partielle il n'y a rien à gagner : l'E85 brûle plus vite, l'avance idéale peut même être plus faible d'environ 3°.
- Donc : on n'avance que là où l'origine retardait à cause du cliquetis (bas régime, pleine charge), par pas de 1°, avec un log de cliquetis.
## Matériel
- Injecteurs : rester sous 80 % d'ouverture, au-delà le débit n'est plus régulier. Pour passer à l'E85 pur, il ne faut donc pas dépasser environ 56 % à l'essence.
- Injection directe : c'est la pompe haute pression qui limite. Durites, joints, pompe et filtre doivent supporter l'éthanol.
- Vidange plus rapprochée : éthanol et eau diluent l'huile sur les petits trajets à froid.
## Rouler à 30 % sans carto
- Aux États-Unis, 94 voitures ordinaires ont roulé un an à 30 % d'éthanol : seulement de petites corrections de sonde. Les points faibles restent le démarrage à froid et la pleine charge, où la sonde corrige peu.
## Flex fuel
- Vrai flex : le calculateur mesure le taux (capteur : fréquence en Hz − 50 = % d'éthanol ; 180 Hz et plus = carburant contaminé) ou l'estime avec la sonde lambda et la jauge après un plein, en 5 à 10 minutes. Cette fonction doit exister dans le logiciel d'origine : modifier des cartes ne la crée pas.
- Mélange de deux jeux de cartes : le carburant suit le taux en ligne droite ; allumage et pression se modifient surtout entre 20 et 60 %.
## Cartes selon le calculateur
- Bosch ME7 : KRKTE, TVUB, FKSTT (démarreur), KFFWL (chauffe), KFZW, LAMFA, LDRXN. KFWKSTT et KFWKSTN sont des pondérations, FNSA et KFNSA ne servent qu'au redémarrage à chaud : ne pas les prendre pour des cartes de froid. La correction automatique s'arrête vers 24,5 %.
- Bosch MED9 / MED17 : KRKATE ou KRKTE, KFPRSOL (rampe), KFFWL.
- Siemens MS4x, et noms voisins sur Simos : ip_tib__n__maf, ip_ti_tco_…_ivvt (temps de base), ip_tipr_cst (première giclée), ip_ti_cst (démarreur), ip_ti_cast (après démarrage, facteur), ip_ti_wup (chauffe), ip_ti_slow_wf / fast_wf (parois), ip_ti_fl (pleine charge, facteur : ne pas y remettre l'éthanol).
## Skoda Fabia / VW 1.2 3 cylindres (HTP)
- 40 kW AWY : Simos 3PD ; 47 kW AZQ : Simos 3PE ; BMD : Simos 3PG. Une université tchèque a essayé ce 1.2 40 kW à l'E85 au banc, avec un boîtier qui allonge l'injection.
- Point faible connu : soupapes d'échappement brûlées. Contrôler la compression avant, et ne jamais rouler pauvre à fond.
- Ces calculateurs Siemens craignent les surtensions : alternateur en bon état, chargeur stable pendant la lecture et l'écriture.
## Loi
- En France, sur route : seul un boîtier homologué, posé par un installateur habilité, avec carte grise modifiée. Une reprogrammation E85 est réservée au circuit ou à la route fermée.
