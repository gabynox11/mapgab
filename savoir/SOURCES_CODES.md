# Sources de la base de codes défaut

- `dtc_base.json` : codes génériques SAE J2012 / ISO 15031-6. Données OBDex (github.com/foerbsnavi/OBDex), domaine public CC0-1.0.
  Libellés, causes, contrôles et symptômes en français : MapGab.
- `dtc_marques.json` : codes constructeur. Wal33D/dtc-database (licence MIT, Copyright (c) 2024 Wal33D (Waleed Judah)) et jseobd (licence MIT, statictoad).

Licence MIT : la copie, la modification et la diffusion sont permises à condition de garder cette mention. Les données sont fournies
« telles quelles », sans garantie. Texte complet : https://opensource.org/license/mit

## Sites lus à la demande (rien n'est recopié ici : MapGab lit la page du code cherché, garde la définition et le lien)

- icarsoft-france.fr et cardiag.me : une page en français par code et par marque.
- wiki.ross-tech.com (éditeur de VCDS) : groupe Volkswagen, en anglais.
- gerritspeek.nl : listes par marque, en anglais (Opel, Fiat, Volvo, BMW / Mini, Ford, Nissan, Toyota, Mazda, Honda, Kia / Hyundai, Mitsubishi, Suzuki, Subaru, Jaguar / Land Rover).

Écartés : les listes Peugeot, Citroën et Mercedes de gerritspeek.nl (mélangées avec des codes Ford) ; les sites qui donnent plusieurs sens
pour un même code et une même marque ; les sites qui refusent la lecture par un logiciel.
Traduction de l'anglais : `mapgab/diag/anglais.py`, par règles et vocabulaire écrit à la main (`donnees/anglais.json`).

## Listes par marque gardées sur chaque PC (jamais publiées)

`mapgab/diag/listes.py` lit une page de liste par marque (cardiag.me en français, gerritspeek.nl en anglais, un fil de forum-peugeot.com en
secours pour Peugeot / Citroën), une fois tous les quatre mois au plus, et l'enregistre dans `bibliotheque/listes_codes.json`. Ce fichier reste
sur le PC : les listes appartiennent à leurs auteurs et ne sont pas redistribuées avec MapGab.
