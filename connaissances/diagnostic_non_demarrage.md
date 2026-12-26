# Diesel common rail qui ne démarre pas (démarreur qui tourne) : ordre de recherche
## À lire pendant le démarreur
1. Tension batterie : pas sous 9,5–10 V. En dessous, le calculateur peut décrocher et rien d'autre n'est fiable. Mettre un chargeur ou un booster d'abord.
2. Régime : environ 200 à 250 tr/min. S'il reste à 0 alors que le moteur tourne : le calculateur ne voit pas le capteur de vilebrequin, donc il ne commande ni pression ni injection. Chercher capteur, prise, fils, cible.
3. Synchronisation arbre à cames / vilebrequin : doit passer à « oui ». Sinon capteur d'arbre à cames, cible, ou calage de la distribution.
4. Pression de rampe : il faut en général 150 à 300 bar pour que l'injection soit autorisée (la consigne lue au démarreur est souvent de 250 à 350 bar). Basse : filtre, air, gavage, doseur ou régulateur, fuite d'un injecteur, pompe HP.
5. Antidémarrage : « reconnu » ou « déverrouillé ».
- Régime à 0 ET pression à 0 : c'est le régime qui manque, ne pas changer la pompe.
## Capteur de vilebrequin
- 2 fils : inductif, se teste en ohms (quelques centaines d'ohms à environ 1 kΩ). 3 fils : effet Hall, ne se teste pas en ohms. Contact mis, prise débranchée, côté faisceau : une broche d'alimentation (environ 5 V, parfois 12 V), une masse, un signal (souvent autour de 5 V au repos).
- Pas d'alimentation : faisceau ou calculateur. Alimentation bonne et toujours 0 tr/min : capteur, entrefer ou cible (sur beaucoup de moteurs, une bague magnétique : une bague montée à l'envers, démagnétisée ou couverte de limaille rend le capteur aveugle).
## Après un changement de moteur ou de distribution
- Vérifier : prises des deux capteurs, masses moteur et boîte, sens et état de la cible du vilebrequin, calage, circuit de gasoil réamorcé, même code moteur que l'ancien (cibles et injecteurs identiques).
## Après une écriture de calculateur
- Ne démarre plus : remettre le fichier d'origine complet. Si le calculateur ne répond plus en OBD : mode recovery de l'outil, sinon bench ou boot. Causes : checksum faux, écriture coupée (batterie), mauvais fichier pour ce matériel.
