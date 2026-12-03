# PARAMETRES_ECU.md
Paramètres moteur — Bosch EDC16C39 (CF4/EOBD), Alfa GT 1.9 JTDm 170 ch
Calculateur : plan Fiat 51836096 · HW 0281015228 · SW 1037395299 · génération EDC16 « CF4 » (Euro 4)
Notation : [DOC] · [OBS] · [DED] · [HYP] · [?] — voir INVENTAIRE_ALFAOBD.md

> **Règle : aucun identifiant ni formule n'est inventé.** Les plages « AlfaOBD » viennent de **tes exports CSV** (valeurs affichées), jamais de son code. Les identifiants viennent du **scan de ton calculateur par ObdLog** ou de sources publiques. Tant qu'un identifiant n'est pas confirmé, il est noté [HYP] et **n'entre pas** dans les tables d'ObdLog comme valeur sûre.

## 1. Couche OBD-II standard (SAE J1979) — à ne pas mélanger
Ces PID sont normalisés (mode `01`) et indépendants de Fiat : régime `0C`, vitesse `0D`, temp. moteur `05`, MAF `10`, pression admission `0B`, charge `04`, pédale `49`… Leur disponibilité dépend du calculateur ; sur ta GT, plusieurs n'ont pas répondu le 17/11 après une session Fiat (retour OBD raté, problème de délai déjà corrigé, pas une absence prouvée) [OBS].

## 2. Couche constructeur — service KWP2000 `21` (ReadDataByLocalIdentifier), adresse 0x10

### 2.1 Paramètres confirmés ou documentés

| Paramètre | Identifiant | Conversion | Unité | Plage | Fiabilité | Source |
|---|---|---|---|---|---|---|
| Consommation instantanée | `21 42` octets 0-1 | brut × 0,0004 | l/h | 0,90 – 1,44 au ralenti | **Confirmé** : AlfaOBD affiche 1,26 l/h au ralenti chaud | Forum mp3car (S8) + recoupement [OBS] |
| Tension batterie (vue calculateur) | `21 BC` octets 0-1 | brut × 12,42 / 0x60D5 (≈ × 0,000505) | V | 14,0 – 14,1 moteur tournant | Moyenne : facteur calé sur un seul point | Forum mp3car (S8) + [OBS] |
| Identification (ASCII) | `21 91` / `92` / `94` / `96`, `21 97` (5 octets) | texte / octets bruts | — | voir INVENTAIRE §2.3 | **Confirmé** (identique à la fiche AlfaOBD et à `1A 9x`) | [OBS] |
| Température FAP | `21 C9` | × 0,02 − 40 | °C | — | **Non applicable** : n'a pas répondu au scan (FAP absent/supprimé) | Forum mp3car (S8) |
| Colmatage FAP | `21 CD` | × 87,86 / 0x167D | % | — | **Non applicable** (idem) | Forum mp3car (S8) |
| Distance depuis régénération | `21 D4` (3 octets) | × 0,1 | km | — | **Non applicable** (idem) | Forum mp3car (S8) |

### 2.2 Paramètres demandés — état d'identification

Plages « AlfaOBD » : tirées de tes `Gauges_Data` des 16 et 17/11 (ralenti chaud → tirage 4767 tr/min). Candidats : scan ObdLog du 17/11 18:34 (5 lignes seulement, moteur pas encore chaud).

| Paramètre | Nom AlfaOBD (écran) | Plage AlfaOBD | Identifiant | Conversion | Fiabilité |
|---|---|---|---|---|---|
| Régime moteur | Tours moteur (tr/min) | 813–909 ralenti ; 4767 maxi | **non identifié** ; `21 59` possible (1031 au ralenti froid) | [HYP] ×1 | [HYP] |
| Pression turbo demandée | Pression suraliment. objectif (mbar) | 1000 ralenti ; 2650 maxi | candidat **`21 58`** (1000 constant au ralenti, 1556 en accélération) | ×1 mbar | [HYP] forte |
| Pression turbo réelle | Pression suraliment. mesurée (mbar) | ~1008 ralenti ; 2929 maxi | candidat **`21 59`** (1031 → 1854) — ou régime, à départager | ×1 mbar | [HYP] |
| Débit d'air demandé | Masse air objectif (mg/injection) | 414 ralenti | candidat `21 4D` (407–433) | ×1 | [HYP] faible |
| Débit d'air mesuré | Masse air mesurée (mg/injection) | 538 ralenti | **non identifié** | — | [?] |
| Signal débitmètre | Période sign. masse air (µs) | 345–428 ralenti | candidat **`21 5D`** (352–404 ralenti, 243 en accélération) | ×1 µs | [HYP] |
| Pression rail demandée | (absente des exports AlfaOBD) | — | **non identifié** | — | [?] |
| Pression rail réelle | Pression gasoil mesurée (bar) | 263–294 ralenti | **non identifié** | — | [?] |
| Température admission | Température air (turbo) / (débitmètre) (°C) | voir CSV | **non identifié** | — | [?] |
| Température moteur | Température de l'eau (°C) | 74–97 | candidat `21 30` (3344→3412 en montant lentement) ; alternative `21 75` | [HYP] × 0,1 − 273,1 | [HYP] |
| Température carburant | (absente des exports) | — | **non identifié** | — | [?] |
| Position pédale | (absente des exports) | — | non identifié en mode Fiat ; PID OBD `49` à tester | — | [?] |
| Commande EGR / position EGR | (absente des exports) | — | non identifié ; **EGR désactivée sur ta voiture** → peu utile | — | [?] |
| Commande géométrie variable | Fermeture soupape overboost (%) | 74,96 ralenti ; plancher 19,99–20 | **non identifié** | — | [?] |
| Pression atmosphérique | Pression atmosphérique (mbar) | 989–999 | candidat **`21 B1`** (988, fixe) ; même valeur dans le bloc `21 F3` octets 3-4 | ×1 mbar | [HYP] forte |
| Quantité injectée | Quantité totale gasoil (mm3/injection) | 6,1 ralenti | **non identifié** | — | [?] |
| Corrections injecteurs | (absentes des exports) | — | **non identifié** | — | [?] |
| Tension batterie | — | — | `21 BC` (voir 2.1) | — | Moyenne |

### 2.3 Observations structurelles sur ton calculateur [OBS/DED]
- 116 identifiants `21 xx` répondent. Ils ont 1 à 36 octets.
- Les blocs **`21 F0` à `21 F7`** (9 à 19 octets) contiennent des **copies** de valeurs d'identifiants simples. Par exemple, `21 F3` octets 3-4 = `03 DC` = `21 B1`, et octets 5-6 = `98 87` = `21 B0`. Autre exemple : `21 F5` octets 9-10 = `21 AD` [OBS]. Ce sont probablement des **groupes de mesures**, plus rapides à lire d'un coup [DED].
- `21 59` et `21 5A` évoluent ensemble (5A ≈ 16 × 59) : c'est sans doute la même grandeur, avec une échelle ou un filtrage différent [DED].
- 5 lignes ne suffisent pas pour trancher. L'identification automatique d'ObdLog demande au moins 15 lignes. La lecture rapide (2.14, non compilée) doit les fournir.

## 3. Procédure de confirmation (dans ObdLog, sans AlfaOBD)
1. Moteur **chaud**, session Fiat ObdLog 2.14, ralenti 20 s, repère « ralenti chaud ».
2. Trois montées à vide, puis un tirage en 3e.
3. Un identifiant passe de [HYP] à **confirmé** seulement si, en même temps :
   - sa valeur au ralenti tombe dans la plage AlfaOBD ;
   - il suit le sens attendu (monte avec le régime, ou descend pour la VNT et la période MAF) ;
   - il n'est pas une copie d'un autre identifiant.
4. Les identifiants confirmés entrent dans la **table ObdLog** (voir ARCHITECTURE_OBDLOG.md), avec leur source et leur date.
