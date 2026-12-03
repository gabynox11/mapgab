# Identifier n'importe quel calculateur (méthode MapGab, toutes marques)
1. Chaîne de famille dans le fichier : EDC15/16/17, MEDC17, MED17, ME7.x, ME9, MD1, MG1, SID80x, PPD1.x, SIMOS, IAW, MJD, Copr.DENSO, MARELLI.
2. Numéros : 0281xxxxxx = Bosch diesel, 0261xxxxxx = Bosch essence, 1037/1039xxxxxx = logiciel Bosch, 5WPxxxx/5WSxxxx = Siemens, 03G906/03L906 = VAG, 55xxxxxx/51xxxxxx = Fiat.
3. Indices : « TSW » + remplissage 0xC3 = EDC15 ; DE CA FE à zone_active+0x3D et « 1037xxxxxx » à +0x10 = EDC16 (C8 : 1 Mo, zone 0x40000 ; C39 : 2 Mo, zone 0x1C0000 ; VAG PD : 0xD0000) ; « SB_V », « NR000 », « Customer. » = EDC17 et plus récent.
4. Base universelle de MapGab : 735 logiciels définis (Subaru, Nissan/Infiniti, BMW, GM, Mitsubishi, VW SIMOS) + tout XDF/A2L/XML RomRaider-EcuFlash importé. Reconnaissance par identifiant interne, n° de logiciel ou structure (axes croissants).
5. Base de n° Bosch (VAGEDCSuite, 3 167 n°) : marque, modèle, code moteur, puissance et couple d'origine.
6. Rien de sûr : demander marque, modèle, moteur à l'utilisateur. Ne jamais inventer une famille.
