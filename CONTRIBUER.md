# Contribuer à MapGab

Merci ! Tout le monde peut proposer des améliorations par *pull request*.

## Ce qui est bienvenu
- **Code** : corrections, nouveaux formats, nouveaux calculateurs, configuration des chemins, tests.
- **Connaissances** (`connaissances/*.md`) : fiches courtes et sourcées (calculateur par moteur, lexique, méthodes).
- **Profils communautaires** (`communaute/profils/<n°logiciel>.json`) : rôles des cartes d'un logiciel précis,
  **trouvés et vérifiés par vous** (sur vos fichiers, vos logs), avec le format ci-dessous.

- **Formes de cartes** (`communaute/formes/*.json`) : dans MapGab, onglet Bibliothèque → « Partager mes formes ».
  Le fichier ne contient que des caractéristiques anonymes (dimensions, plages d'axes et de valeurs, rôle) : ni
  adresse, ni nom de carte, ni donnée de fichier. Elles peuvent avoir été apprises chez vous à partir d'une
  définition : seule la forme est partagée, jamais son contenu. Déposez le fichier dans `communaute/formes`.

- **Signatures de calculateurs** (`communaute/signatures.json`) : motifs (expressions régulières courtes) qui
  reconnaissent une famille (`DCM6\.2`, `SID807`…) ou une référence constructeur. Ajoutez les vôtres dans
  `bibliotheque/signatures_locales.json` (même format) : MapGab les utilise tout de suite et les partage tout seul à
  la fermeture (un motif trop long ou « explosif » est refusé).
- **Profils de familles** (`communaute/familles/*.json`) : format des cartes (16 bits, 8 bits, virgule flottante,
  axes partagés, ordre des octets), type de protection (checksum/signature, à titre d'information), plages de
  valeurs plausibles. Corrigez-les ou ajoutez-en dans `bibliotheque/familles_locales/` ; proposez-les ici par pull
  request, avec ce qui a été vérifié et sur quels fichiers. Les profils marqués `a_confirmer` attendent justement ça.

## Sécurité des mises à jour et des données partagées
- Chaque version de MapGab est **signée** par le poste qui la publie : un MapGab n'installe que les fichiers de la
  liste signée (`signature_version.json`). Une modification faite directement sur GitHub, même par quelqu'un qui
  aurait un jeton, n'est pas installée tant qu'elle n'est pas signée.
- Les formes, rôles et mesures envoyés par la communauté sont **croisés** : une donnée n'est utilisée que si
  plusieurs sources différentes disent la même chose (3 pour une forme, 2 pour un rôle prouvé par un log). Seule,
  elle reste « non confirmée » et ne sert jamais à un profil ni à un stage ; aberrante ou contredite, elle est
  écartée.

## Ce qui est refusé
- Tout fichier calculateur (`.bin`, `.ori`, `.hex`…), projet WinOLS, DAMOS ou A2L constructeur, ou des adresses copiées
  d'une définition protégée.
- Toute fonction de suppression ou de désactivation du FAP/DPF, de l'EGR, de l'AdBlue/SCR, du catalyseur ou des sondes.
- Des données personnelles : VIN, plaques, noms de clients ou de garages.
- Des checksums, drivers ou modules copiés d'un logiciel commercial.

## Format d'un profil communautaire
```json
{
  "logiciel": "1037xxxxxx",
  "calculateur": "Bosch EDC16C39",
  "vehicule": "Marque Modèle Moteur ch (années)",
  "cartes": {"consigne_turbo": ["0x1E172C"], "limiteur_couple": "0x1CBE72"},
  "moteur": {"puissance_origine_ch": 150, "couple_origine_nm": 305},
  "verifie": "comment vous l'avez vérifié (logs, comparaison origine/modifié…)",
  "auteur": "pseudo"
}
```
Rôles possibles : `demande_conducteur`, `limiteur_couple`, `couple_vers_quantite`, `limiteur_fumee`,
`consigne_turbo`, `turbo_max`, `consigne_rail`, `duree_injection`.

## Avant d'envoyer
- `python -m py_compile mapgab/*.py` sans erreur ; décrire ce qui a été testé, et sur quoi.
- Une modification = un sujet. Les messages et l'interface sont en français.
