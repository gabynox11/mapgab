# Bosch EDC17 / MD1 (diesel récents)
## Fichier
- EDC17 : processeur Infineon TriCore, petit octet d'abord (little endian), 2 à 4 Mo. MD1 : Infineon Aurix, 4 à 8 Mo.
- Une partie des cartes a ses axes rangés ailleurs (axes partagés) : elles sont invisibles à la recherche automatique. Il faut un A2L, un DAMOS, WinOLS ou ECM.
- Régime souvent codé ×2 : diviser par 2 la valeur brute (facteur 0,5) selon la version.
## Facteurs de réduction
- Valeur 8192 dans une carte de correction = 100 %, donc aucune réduction. 7000/8192 = 0,85, donc −15 %. Ces cartes dépendent de la température d'air, d'eau, d'huile, des gaz d'échappement. Elles expliquent une puissance qui baisse à chaud : on les garde, ce sont des protections.
## Limiteurs qui se cachent
- Limiteur principal régime × pression atmosphérique, plus un limiteur par rapport engagé, plus une valeur unique de couple maxi d'entrée de boîte (Tra_trqInMax_C, souvent une par rapport en boîte auto). Un seul oublié et le stage ne change rien.
- Surveillance du couple : le calculateur compare le couple réel et le couple attendu ; un écart trop grand déclenche le mode dégradé. D'où l'intérêt de garder les conversions couple ↔ quantité cohérentes.
## Protections
- Checksum par blocs + signature RSA. TPROT (Tuning Protection) : verrou qui empêche l'écriture par la prise OBD sur beaucoup d'EDC17 ; il faut alors un outil compatible, le bench ou le boot.
- MD1/MG1 : module de sécurité matériel (HSM), démarrage signé ; lecture en bench le plus souvent, parfois après déverrouillage chez le fournisseur de l'outil. Un fichier lu crypté ne contient que du bruit : refaire la lecture en clair.
