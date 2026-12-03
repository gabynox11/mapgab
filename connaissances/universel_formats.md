# Ordre des octets et formats de définition (toutes marques)
Petit-boutiste (Intel) : C167/ST10 (EDC15, ME7, MSA, M5.x), TriCore (EDC17, MED17, MD1, MG1, SIMOS18).
Gros-boutiste (Motorola) : PowerPC MPC5xx (EDC16, ME9, MED9, SID803, PPD), SH2/SH7055/SH7058 (Subaru, Nissan, Mitsubishi Evo X), H8 (Mitsubishi), 68HC16 (anciens Subaru, Denso), 68332 (GM P59/P01, Ford EEC-V).
Test simple : un axe régime lu en 16 bits doit monter proprement (500, 1000, 1500…).
Cartes Bosch : EDC16/17 = [nX][nY][axe X][axe Y][valeurs] ; EDC15 = ID d'axe 16 bits + longueur avant chaque axe.
XDF (TunerPro) : adresse, bits, drapeaux signé/LSB/colonne, équation X*facteur+décalage.
XML RomRaider/EcuFlash : identifiant interne (adresse + chaîne), héritage d'une « base », storagetype + expression.
A2L/Damos : référence constructeur ; adresses mémoire calculateur (TriCore : retirer 0x80000000 / 0xA0000000).
me7-tools : motifs de code C167 qui retrouvent KFMIOP, KFZW, LDRXN, MLHFM… quelle que soit la version.
