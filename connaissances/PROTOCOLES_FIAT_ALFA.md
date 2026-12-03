# PROTOCOLES_FIAT_ALFA.md
Inventaire des protocoles (Fiat / Alfa Romeo / Lancia) utiles à ObdLog
Notation : [DOC] documenté · [OBS] observé sur ta GT · [DED] déduction · [HYP] hypothèse · [?] non identifiable

> Règle appliquée : **aucun protocole n'est exclu parce qu'AlfaOBD l'utilise.** Un protocole est une couche de communication publique (norme) ; ObdLog peut en avoir besoin indépendamment d'AlfaOBD.

## 1. Séparation des couches (à respecter dans le code)

| Couche | Exemples | Qui la parle | Où dans ObdLog |
|---|---|---|---|
| **Interface (ELM327/STN)** | `ATZ`, `ATSP5`, `ATSH8110F1`, `ATIB10`, `ATMA`… | Le téléphone parle **à l'interface** | `Elm327`, `BtTransport` |
| **Physique / transport véhicule** | K-line ISO 14230-2, CAN ISO 11898 + ISO-TP ISO 15765-2 | L'interface parle **au bus** | réglé par les AT |
| **Application OBD-II standard** | SAE J1979 modes `01` `03` `04` `07` `09` | Calculateur, réponses normalisées | ObdLog « OBD standard » |
| **Application constructeur** | KWP2000 `1A` `21` `18` `14` `3E` (Fiat), UDS `22` `19` `14` | Calculateur, contenu propre à Fiat/Bosch | ObdLog « mode Fiat » |

Les commandes AT ne sont **jamais** envoyées au calculateur ; les chaînes hexadécimales le sont [DOC ELM].

## 2. Inventaire

### P1 — ISO 14230 KWP2000 sur K-line, mode constructeur Fiat (adressage physique)
| Rubrique | Contenu |
|---|---|
| Rôle | Diagnostic constructeur : identification, mesures, défauts du calculateur moteur |
| Transport | K-line, **broche 7** de la prise OBD pour moteur/boîte [DOC AlfaOBD help] ; 10400 bauds ; init rapide (fast init) |
| Format | En-tête 3 octets `81 <cible> F1` (format+longueur, adresse cible, testeur F1) [OBS] |
| Véhicules / calculateurs | **Ta GT : EDC16C39 à l'adresse 0x10** [OBS 17/11 18:33 : `1A97` → `5A97FD86C40420`] ; autres modèles K-line Fiat/Alfa/Lancia [DOC AlfaOBD : « supports … many of the K-Line units »] |
| Services observés sur ta GT | `81` startCommunication (via fast init de l'ELM), `1A` ReadECUIdentification, `21` ReadDataByLocalIdentifier (116 identifiants répondent), `18` ReadDTCByStatus, `14` ClearDiagnosticInformation, `3E` TesterPresent [OBS] ; codes de service normalisés ISO 14230-3 [DOC] |
| Paramètres de com. | `ATSP5` (ISO 14230-4 fast init) ou `ATSP4` (5 baud), `ATIB10` (10400 bauds), `ATSH81 10 F1`, `ATWM81 10 F1 3E` (maintien de session), `ATST` (délai), `ATAL` [OBS code ObdLog 2.8+] |
| Contraintes temps | Une nouvelle init est refusée tant que l'ancienne session vit encore (**~5 s**, P3max) [OBS 17/11 : BUS INIT ERROR puis « UNABLE TO CONNECT » au retour OBD] |
| Limites interface | ELM : K-line **uniquement broche 7** ; unités < 10400 bauds non gérées [DOC AlfaOBD help] |
| Sources | ISO 14230-3 (sommaire public), tableau des SID (IME Actia), AlfaOBD Android Help, tes paquets ObdLog |
| Utilité ObdLog | **À CONSERVER — prioritaire** (seule voie vers la vraie pression turbo de ta GT) |

### P2 — ISO 14230-4 KWP2000 « OBD-II légal » sur K-line
| Rubrique | Contenu |
|---|---|
| Rôle | Diagnostic OBD-II normalisé (SAE J1979) transporté sur K-line |
| Transport | K-line broche 7 ; `ATSP4` (5 baud) / `ATSP5` (fast) ; adressage **fonctionnel** (cible 0x33, testeur F1), en-tête construit par l'ELM par défaut [DED d'après le fonctionnement ELM ; octet de format non vérifié ici] |
| Calculateurs | Moteurs européens 2001–2008 environ, dont EOBD de ta GT [DED : la fiche AlfaOBD indique « CF4/EOBD »] |
| Utilité ObdLog | **À CONSERVER** (mode OBD standard : régime, vitesse, température, MAF, défauts P0…) |

### P3 — ISO 9141-2 (K-line, init 5 baud)
| Rôle | OBD-II légal ancien (avant ~2001) |
|---|---|
| Transport | K-line (+ L-line), `ATSP3` [DOC ELM] |
| Calculateurs | Fiat/Alfa/Lancia anciens [DED] ; non observé sur ta GT |
| Utilité ObdLog | **À CONSERVER** (gratuit : géré par l'ELM, utile pour d'autres voitures) |

### P4 — ISO 15765-4 CAN 11 bits 500 kbit/s (OBD-II sur CAN)
| Rôle | OBD-II légal sur CAN (adresses `7DF` / `7E0`→`7E8`) |
|---|---|
| Transport | CAN broches 6/14, ISO-TP [DOC] ; `ATSP6` |
| Calculateurs | Fiat/Alfa post-2008 environ [DED] ; **pas de réponse sur ta GT à 500 kbit/s** [OBS 17/11 : écran figé, aucune trame] |
| Utilité ObdLog | **À CONSERVER** (indispensable pour d'autres modèles) |

### P5 — ISO 15765-4 CAN 29 bits (adressage normal fixe `18DA10F1` / `18DAF110`)
| Rôle | Diagnostic CAN 29 bits (OBD légal et constructeur sur Fiat récents) |
|---|---|
| Transport | CAN 500 kbit/s 29 bits, `ATSP7`, en-têtes `ATSHDA10F1` / `ATSHDB33F1` [OBS code ObdLog] |
| Calculateurs | Fiat/Alfa/Lancia récents (EDC16 CF5, EDC17, Marelli) [HYP — non observé chez toi] |
| Utilité ObdLog | **À CONSERVER** (architecture évolutive) |

### P6 — B-CAN Fiat « confort » 50 kbit/s (écoute passive)
| Rubrique | Contenu |
|---|---|
| Rôle | Bus confort (tableau de bord, body computer) ; ObdLog l'**écoute** sans rien émettre |
| Transport | **Sur ta GT : broches 6/14, 50 kbit/s 11 bits** (`ATPBC00A` + `ATSPB`, filtre `ATCF`/`ATCM`, `ATMA`) [OBS 17/11 12:04 : 17 identifiants, ex. 0x281 à 20/s, 0x286 à 10/s] |
| Contenu décodé | 0x281 régime/temp. eau/débit carburant ; 0x286 vitesse ; 0x2A0 vitesse+odomètre ; 0x180 frein ; 0x6C3 conso ordinateur de bord [OBS, décodage ObdLog par corrélation] |
| Remarque | La doc AlfaOBD décrit 6/14 comme « high-speed CAN » de façon générale [DOC] ; **sur la GT on y voit 50 kbit/s** [OBS] → dépend du modèle |
| Utilité ObdLog | **À CONSERVER** (catégorie Châssis : vitesse, frein, conso rapides) |

### P7 — Autres bus Fiat/Alfa sur la prise OBD (autres modèles)
| Bus | Broches | Modèles cités | Source | Utilité |
|---|---|---|---|---|
| CAN moyenne vitesse (MS-CAN) | 3/11 | — | [DOC AlfaOBD] | C – à étudier (le vLinker MC+ gère le MS-CAN [DOC Vgate]) |
| CAN basse vitesse | 1/9 | Giulietta, MiTo, 4C, 500, Grande Punto, Punto Evo… | [DOC AlfaOBD] | C – à étudier (nécessite un câble de dérivation) |
| 2ᵉ CAN haute vitesse | 12/13 | Giulia, Stelvio, Tonale, 500X… | [DOC AlfaOBD] | C – à étudier |
| K-lines secondaires (ABS, airbag, clé…) | 1, 3, 8, 9… selon modèle | Fiat (brochage type) | [DOC AlfaOBD help, forum Multiecuscan] | C – nécessitent un pontage vers la broche 7 ; **ne pas ponter sur MiTo/Giulietta/500/Grande Punto/Ducato 250** [DOC AlfaOBD help] |

### P8 — UDS ISO 14229 (sur CAN)
| Rôle | Successeur de KWP2000 sur les calculateurs CAN récents (`22` ReadDataByIdentifier, `19` ReadDTCInformation, `14` Clear) [DOC] |
|---|---|
| Calculateurs | Fiat/Alfa récents (EDC17, etc.) [HYP — non observé chez toi] |
| Utilité ObdLog | **C – à étudier** (lecture seule uniquement) |

### P9 — Passerelle de sécurité (SGW) 2018+
| Rôle | Bloque l'accès diagnostic sans module de contournement matériel [DOC AlfaOBD] |
|---|---|
| Utilité ObdLog | **A – à exclure** (hors périmètre : véhicules 2018+, matériel tiers) |

## 3. Sélection, initialisation et identification d'un calculateur K-line Fiat (ce qu'ObdLog fait déjà) [OBS]
1. `ATZ`, `ATE0`, `ATL0`, `ATS0` — réglages de l'interface
2. `ATSP5`, `ATIB10`, `ATAL`, `ATST62` — protocole et délais
3. `ATSH81 10 F1` — choix du calculateur (adresse 0x10)
4. Première requête `1A 97` → l'ELM fait l'init rapide (`81`) puis transmet ; réponse `5A 97 …` = calculateur présent
5. `ATWM81 10 F1 3E` — message de maintien de session envoyé par l'ELM
6. Identification `1A 80/90/91/92/94/95/97`
7. Fin : `ATPC` puis **attendre ≥ 5 s** avant toute nouvelle init (corrigé dans 2.14, non compilée)

Adresses K-line : seule **0x10 (moteur)** est confirmée sur ta voiture. Un module a répondu en 0x20 le 16/11 sans identification lisible [OBS] ; il n'est **pas** le moteur. Aucune autre adresse n'est inventée ici.
