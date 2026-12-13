# Mettre en ligne le relais MapGab (une seule fois, environ 15 minutes)

Le relais reçoit les fichiers anonymes que chaque MapGab partage à sa fermeture (formes, logs), les contrôle,
puis les publie sur GitHub dans `communaute/…`. Les utilisateurs n'ont rien à faire et pas besoin de compte GitHub.
Ta clé GitHub reste rangée au secret dans le relais : elle n'est jamais dans MapGab.

Tout est gratuit (offre gratuite de Cloudflare : 100 000 envois par jour).

---

## Étape 1 : créer la clé GitHub (limitée au projet MapGab)

1. Ouvre https://github.com/settings/personal-access-tokens/new (connecté à ton compte GitHub).
2. **Token name** : `relais-mapgab`. **Expiration** : 1 an (ou plus).
3. **Repository access** : *Only select repositories* → choisis **mapgab**.
4. **Permissions › Repository permissions** :
   - **Contents** : *Read and write*
   - **Pull requests** : *Read and write*
5. Clique **Generate token** et **copie** la clé (elle commence par `github_pat_…`).
   Ne la colle nulle part ailleurs qu'à l'étape 3, et ne l'envoie à personne (ni à Claude).

## Étape 2 : créer le relais chez Cloudflare

1. Crée un compte gratuit sur https://dash.cloudflare.com/sign-up (adresse e-mail + mot de passe).
2. Dans le menu de gauche : **Compute (Workers)** › **Workers & Pages** › **Create** › **Create Worker**
   (modèle « Hello World »).
3. Donne-lui le nom **mapgab-relais**, puis **Deploy**.
4. Clique **Edit code**, efface tout le code affiché, puis colle tout le contenu du fichier `worker.js`
   (ouvre-le avec le Bloc-notes, Ctrl+A, Ctrl+C, puis Ctrl+V dans l'éditeur Cloudflare).
5. Clique **Deploy** (en haut à droite).

## Étape 3 : régler le relais

Dans le Worker **mapgab-relais** › **Settings** › **Variables and Secrets** › **Add** :

| Type   | Nom            | Valeur                                    |
|--------|----------------|-------------------------------------------|
| Secret | `GITHUB_TOKEN` | la clé copiée à l'étape 1                 |
| Text   | `DEPOT`        | `gabynox11/mapgab`                        |
| Text   | `MODE`         | `relecture` (conseillé pour commencer)    |

Clique **Deploy** pour enregistrer.

*Facultatif (anti-spam : un envoi par poste toutes les 6 heures)* : **Storage & Databases › KV › Create**
(nom `mapgab-limites`), puis dans le Worker › **Settings › Bindings › Add › KV namespace** :
nom de variable `LIMITES`, espace `mapgab-limites`.

## Étape 4 : donner l'adresse du relais à MapGab

Adresse du relais en service : `https://mapgab-relais.psn45200.workers.dev/` (déjà mise dans `communaute/relais.json`).

En haut de la page du Worker, copie son adresse,
et donne-la à Claude (ce n'est pas un secret). Claude la met dans MapGab (`communaute/relais.json`) :
tous les MapGab la reçoivent à la prochaine mise à jour et partagent ensuite tout seuls à chaque fermeture.

Vérification : en ouvrant cette adresse dans un navigateur, tu dois voir `{"relais":"mapgab","ok":true}`.

---

## Au quotidien

- **Mode `relecture`** : chaque poste a sa propre proposition sur GitHub (onglet *Pull requests* du projet),
  mise à jour à chaque envoi. Tu l'acceptes d'un clic (**Merge**) quand elle te convient.
- **Mode `direct`** : remplace `relecture` par `direct` dans les réglages : les fichiers contrôlés sont publiés
  tout de suite, sans relecture.
- Ce qui est refusé d'office : autre format que MapGab, champs non prévus, fichier trop gros, numéro de châssis,
  position GPS, adresse e-mail, chemin de fichier, nom de client.
- Pour tout arrêter : supprime la variable `GITHUB_TOKEN` (ou la clé sur GitHub) ; MapGab revient au partage
  préparé + un clic.
