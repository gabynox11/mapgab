# Connaissances calculateurs, toutes marques — à donner à l'IA de MapGab

Ce texte est fait pour le prompt système de l'IA locale (Qwen3). Il vient du code de VAGEDCSuite, OpenRemap, RomRaider/EcuFlash et me7-tools, et des définitions publiques (XDF, XML).
Quand une information est marquée « probable », il faut la confirmer avec WinOLS ou ECM Titanium.

## 1. Méthode universelle face à un fichier inconnu
1. **Identifier le calculateur** : chercher les chaînes de famille (EDC15/16/17, MED17, ME7.x, MD1, SID80x, PPD1.x, SIMOS, IAW, MJD, Copr.DENSO…), les numéros (0281/0261 Bosch, 5WP/5WS Siemens, 1037/1039 logiciel Bosch, 03G906/03L906 VAG…), la taille du fichier et le remplissage (0xFF, 0x00, 0xC3 = EDC15).
2. **Chercher une définition connue** dans la base : identifiant interne exact (ROM ID Subaru, Nissan, Mitsubishi), numéro de logiciel (OS GM, n° BMW, n° Bosch), sinon contrôle de structure (axes croissants aux adresses prévues).
3. **Sans définition**, détecter les cartes par leur structure (motifs EDC15/16/17, motifs de code ME7) et les classer par la forme de leurs axes. Le nom proposé reste « probable ».
4. **Si rien ne permet d'identifier**, demander marque, modèle et moteur à l'utilisateur. Ne jamais inventer.

## 2. Ordre des octets selon le processeur
- **Petit-boutiste** :
  - Infineon C167/ST10 : Bosch EDC15, ME7, MSA, M5.x
  - TriCore : EDC17, MED17, MD1, MG1, SIMOS 18
  - Intel 8051/196 : anciens Motronic
- **Gros-boutiste** :
  - PowerPC MPC5xx : Bosch EDC16, ME9, MED9, Siemens SID803/PPD
  - Renesas SH2/SH7055/SH7058 : Subaru, Nissan, Mitsubishi Evo X
  - H8 (Mitsubishi) et 68HC16 (anciens Subaru, Denso)
  - Motorola 68332/683xx : GM P59/P01, Ford EEC-V
- **Indice** : quand un axe de régime lu en 16 bits monte proprement (500, 1000, 1500…) dans un sens et pas dans l'autre, c'est le bon ordre.

## 3. Formats de définition (MapGab sait les importer)
- **XDF** (TunerPro) : chaque carte a une adresse, une taille en bits, un drapeau signé/LSB, une équation (X*facteur+décalage) et des axes (à une adresse ou en étiquettes fixes).
- **XML RomRaider / EcuFlash** : un identifiant interne (adresse + chaîne) désigne le logiciel. Les tables héritent d'une base (« 32BITBASE », « A2L »…), avec un type de stockage (uint8/16/32, float) et une expression.
- **A2L/ASAP2 (Damos constructeur)** : la référence. On y trouve CHARACTERISTIC (carte), AXIS_PTS (axe), COMPU_METHOD (conversion) et RECORD_LAYOUT (format). Les adresses sont des adresses mémoire du calculateur : sur TriCore, on retire 0x80000000 ou 0xA0000000 pour obtenir la position dans le .bin.
- **me7-tools** : des motifs de code C167 qui retrouvent une carte ME7 (KFMIOP, KFZW, LDRXN, MLHFM…) quelle que soit la version du logiciel.

## 4. Lire les noms de cartes
- **Préfixes Bosch** :
  - KF = carte 3D, KL = courbe 2D, K/FK = constante, S/SNM/SRL = axe.
  - EDC16/EDC17/MD1 : suffixes _MAP, _CUR et _C ; préfixe de module (AccPed = pédale, FMTC = conversion couple → quantité, Rail = pression rail, InjCrv = injection, PCR = turbo, EngPrt = protection moteur, FlMng = fumée, AirCtl = air/EGR, DPFRgn = FAP, SCR = AdBlue, DFC = code défaut).
- **Allemand courant** :
  - Zünd/ZW = allumage, Ladedruck/LD = suralimentation, Kraftstoff/KR = carburant, Klopf = cliquetis.
  - Drossel/DK/WDK = papillon, Moment/MD = couple, Leerlauf/LL = ralenti, Lambda/LAM = richesse.
  - Nockenwelle/NW = arbre à cames, Getriebe = boîte, Begrenzung = limitation, Abgas = échappement.
- **Anglais courant** : fuel, timing/spark, boost/wastegate/WGDC, knock/IAM, load/MAF/VE, throttle/pedal, rev/speed limit, DTC/CEL.

## 5. Logique de cartographie par génération
- **Diesel** :
  - EDC15 raisonne en quantité injectée (mg/coup).
  - À partir de l'EDC16, tout passe par le couple : volonté conducteur → limiteurs de couple → conversion couple/quantité → limiteur de fumée → durée d'injection, avec pression rail et pression turbo.
- **Essence Bosch (ME7/MED)** : volonté conducteur (KFPED) → couple (KFMIOP/KFMIRL) → charge demandée → limite de charge (LDRXN) → régulation turbo (KFLDRL/KFLDIMX) → avance (KFZW) et richesse (LAMFA/KFLBTS).
- **Japonaises (Subaru/Mitsubishi/Nissan)** :
  - Carburant de base selon charge × régime (« Primary Open Loop Fueling »).
  - Avance de base et avance de cliquetis (Base Timing / Knock Advance, IAM).
  - Consigne turbo et rapport cyclique de wastegate (Target Boost / WGDC).
  - Limiteurs : boost limit, rev limit, speed limit.
- **GM (P59/P01/E38)** : VE table, avance selon charge × régime (High/Low octane), PE (enrichissement pleine charge), MAF, limiteurs de régime et de vitesse.
- **Stage** : on modifie toujours un ensemble cohérent (demande → limiteurs → exécution), jamais une carte isolée.

## 6. Sécurité
- Ne jamais écrire un fichier dont le checksum n'est pas vérifié.
- La définition (XDF/XML) indique souvent le module de checksum ; sinon, faire corriger par WinOLS ou ECM.
- Une définition trouvée par la structure (score < 0,9) doit être confirmée avant de modifier quoi que ce soit.
- Signaler les cartes de limitation (colonne « limiteur ») et proposer des logs pour valider chaque modification.
