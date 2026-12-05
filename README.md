# MapGab

🇬🇧 [English summary](README.en.md) · 💬 [Discussions](https://github.com/gabynox11/mapgab/discussions) · 🚗 [Proposer mon calculateur](https://github.com/gabynox11/mapgab/issues/new/choose)

**Atelier de cartographie moteur local, assisté par une IA locale.** MapGab analyse les fichiers de calculateurs moteur
(lectures `.bin`, HEX, S19…), retrouve les cartes, identifie le véhicule, prépare des stages, les vérifie par un banc
virtuel et par vos logs réels, et exporte le tout vers WinOLS ou TunerPro. Tout tourne sur votre PC : aucun fichier
n'est envoyé dans le cloud. Projet en français, open source, ouvert aux contributions.

> ⚠️ **Avertissement — à lire.** La modification d'un calculateur moteur peut endommager le moteur, la transmission ou
> le calculateur, annuler la garantie et rendre un véhicule non conforme. Sur route ouverte, les règles d'homologation et
> d'antipollution de votre pays s'appliquent. MapGab est fourni **sans aucune garantie** (licence GPL-3.0). Vous êtes seul
> responsable de ce que vous écrivez dans un calculateur. MapGab **ne contient et n'accepte aucune fonction de
> suppression du FAP, de l'EGR, de l'AdBlue/SCR ou du catalyseur**.

## Aperçu

| Fichier et identification | Expertise automatique |
|---|---|
| ![Fichier](docs/captures/01_fichier.png) | ![Expertise](docs/captures/02_expertise.png) |
| **Cartes (vue 3D, rôles reconnus)** | **Stages** |
| ![Cartes](docs/captures/03_carte_3d.png) | ![Stages](docs/captures/04_stages.png) |
| **Banc virtuel** | **Bibliothèque et reconnaissance par la forme** |
| ![Banc virtuel](docs/captures/05_banc_virtuel.png) | ![Bibliothèque](docs/captures/06_bibliotheque.png) |

*Captures réalisées sur un fichier de démonstration (EDC16C39), VIN effacé.*

## Ce que fait MapGab

- **Lecture et identification** : formats bruts, Intel HEX, Motorola S19 ; famille de calculateur (Bosch EDC15/16/17,
  ME7/MED, Siemens SID/PCR, Marelli, Delphi…), n° logiciel et matériel, VIN.
- **Cartes** : détection automatique (EDC15/16/17), **rôle reconnu par la forme** (turbo, couple, fumée, rail,
  injection…) grâce à des formes anonymes partagées par la communauté (`communaute/formes`), reconnaissance par une bibliothèque de fichiers apprise sur vos
  propres paires origine/modifié, import de définitions **A2L, DAMOS, XDF, map packs WinOLS (.kp)**.
- **Véhicule** : marque, modèle, moteur déduits du fichier, du VIN (décodage hors ligne + NHTSA), du nom de fichier et
  d'une base ouverte de 31 000 moteurs ; fiche technique (ch, Nm, cylindrée) recoupée sur Internet.
- **Expertise automatique** : intégrité du fichier, comparaison avec l'origine et la version précédente, cohérence des
  modifications (copies parallèles oubliées, consignes plafonnées, cartes saturées), points de vigilance (turbo, fumée,
  embrayage, rail, EGT) et corrections proposées.
- **Stages et banc virtuel**, profil moteur par logiciel, limites matérielles avec tolérance réglable.
- **Logs** : diag OBD/KWP intégré (ELM327), import des logs d'applis ; affinage régime par régime et montée par crans
  tant que les limites sont respectées.
- **Assistant IA local** (Ollama, sur le PC ou un téléphone du réseau), dictée vocale locale (whisper.cpp), jargon du
  métier compris.
- **Catalogue** de tous vos fichiers (Marque › Modèle › Calculateur › Logiciel), empreintes de contenu pour retrouver un
  fichier proche, export **map pack WinOLS (.kp)** et **XDF**.
- Pilotage optionnel d'outils tiers installés par l'utilisateur dans une VM (WinOLS, ECM Titanium) : **leurs licences
  sont à votre charge**, MapGab ne fournit ni ne contourne aucun logiciel.

## Installation (Windows 10/11)

**Le plus simple : [télécharger MapGab-Setup.exe](https://github.com/gabynox11/mapgab/releases/latest)**, double-cliquer,
puis « Suivant ». Python et tous les modules sont inclus, rien à installer avant ; l'assistant IA (Ollama + modèle
qwen3:4b) s'installe en cochant une case. Raccourcis Bureau et menu Démarrer, désinstallation propre depuis
« Applications » (vos fichiers, profils et bibliothèque sont gardés).

> Windows peut afficher « Windows a protégé votre ordinateur » : l'installateur n'est pas signé (certificat payant).
> Cliquez sur *Informations complémentaires → Exécuter quand même*. Le code est entièrement lisible ici.

**Installation manuelle (développeurs)** : Python 3.12+, télécharger ce dépôt, `installer.bat` puis `lancer.bat`.
Optionnel : Ollama (https://ollama.com) pour l'assistant IA ; `xdfkit.exe` (https://github.com/nyetlabs/xdfkit) dans
`outils\xdfkit\` pour les map packs. Déposez vos fichiers dans `fichiers\` : ils restent chez vous.

Certains réglages (chemins des VM, lecteurs de sauvegarde) sont encore propres à la machine d'origine : voir
`mapgab/vmwinols.py` et `mapgab/ecm.py`. Les rendre configurables est une bonne première contribution.

## Mises à jour automatiques

À chaque démarrage, MapGab vérifie s'il existe une nouvelle version sur GitHub. Si oui, il la contrôle (aucun
fichier cassé n'est installé), garde une copie des fichiers remplacés dans `sauvegardes\mises_a_jour\`, l'installe
et redémarre tout seul. **Vos fichiers, profils, bibliothèque et logs ne sont jamais touchés.** Pour désactiver les
mises à jour, créez un fichier vide `pas_de_mise_a_jour.txt` à la racine du dossier MapGab.

## Contribuer

Voir [CONTRIBUER.md](CONTRIBUER.md) : code, connaissances, profils de calculateurs vérifiés. **Ne publiez jamais** un
fichier calculateur, un DAMOS/A2L constructeur ou des données personnelles (VIN, plaques, noms de clients).

## Crédits et licences

- MapGab : **GPL-3.0** (voir `LICENSE`).
- xdfkit (nyetlabs) : LGPL-3.0, utilisé comme programme séparé (`outils/xdfkit`).
- Base de véhicules `donnees/vehicules` : gor3a/vehicle-makes-models, **ODbL 1.0** (`donnees/vehicules/LICENSE-DATA`).
- Signatures d'identification `savoir/donnees/signatures_ecu_openremap.json` : dérivées d'OpenRemap (v-arapidis), MIT.
- Données VAGEDCSuite et me7-tools : non incluses (licence non précisée) ; le module `savoir` fonctionne sans.
- whisper.cpp (MIT) et ses modèles sont téléchargés à l'installation ; Ollama et les modèles Qwen ont leurs propres licences.
