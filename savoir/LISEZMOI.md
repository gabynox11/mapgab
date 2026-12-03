# MapGab_Savoir v2 : base de connaissances calculateurs, toutes marques

Ce dossier donne à MapGab de quoi reconnaître un calculateur, retrouver ses cartes et en comprendre le rôle, quelle que soit la marque. Il tourne avec Python 3.10 ou plus récent, sans rien installer. Il ne modifie jamais un .bin.

## Contenu
| Fichier | Rôle |
|---|---|
| `mapgab_savoir.py` | Analyse d'un .bin : identification, détection des cartes EDC15/16/17, motifs ME7, classement, checksum EDC15, recherche dans la base. |
| `mapgab_base.py` | Base universelle SQLite : import, correspondance bin ↔ définition, lecture des valeurs physiques, rôle des cartes en français. |
| `mapgab_import.py` | Importeurs universels : TunerPro **XDF**, **RomRaider** XML, **EcuFlash** XML, **A2L/ASAP2** (Damos), **me7-tools**. |
| `donnees/mapgab_savoir.db` | **735 logiciels et 287 165 cartes définies** (voir le détail plus bas). |
| `donnees/signatures_ecu_openremap.json` | Identification de 35 familles : Bosch EDC1 à EDC17, M1.x à M5.x, ME7/ME9/MED, MP9, Mono, LH ; Siemens PPD/SID/SIMOS/MS43/GS20 ; Marelli IAW/MJD ; Delphi Multec ; Denso ; Hitachi. |
| `donnees/me7_motifs.json` | 74 motifs ME7 (Audi/VW, BMW, Smart, Volvo). |
| `donnees/glossaire_symboles.json` | Symboles Bosch et EDC17/MD1 les plus courants, avec leur rôle. |
| `donnees/regles_maps_vagedcsuite.json`, `donnees/base_calculateurs_vagedcsuite.json` | Règles EDC15/16/17 et 3 167 numéros Bosch (déjà présents en v1). |
| `CONNAISSANCES_IA.md` | Savoir à ajouter au prompt de l'IA locale. |
| `tests/` | `test_synth.py` et `test_base.py`. |

### Contenu de la base
| Marque | Logiciels | Source |
|---|---|---|
| Subaru | 334 | RomRaider / EcuFlash |
| Nissan + Infiniti | 188 | RomRaider (Pytrex) |
| BMW (B58, N20, N55, S55, S58, S63, MSS54…) | 140 | XDF |
| General Motors (P59, P01, E38, E54…) | 58 | XDF |
| Mitsubishi | 9 | EcuFlash |
| VW/Audi SIMOS | 6 | XDF |

Chaque carte de la base a un **rôle en français** : injection, avance, turbo, couple, charge/air, lambda, cliquetis, papillon/pédale, limiteur de régime ou de vitesse, ralenti, démarrage, températures, EGR, FAP/AdBlue, distribution variable, boîte, diagnostic/DTC, capteurs, pops & bangs, antidémarrage. Elle porte aussi un indicateur **limiteur**.

## Utilisation
```
python mapgab_savoir.py "F:\cartos\fichier.bin"           (résumé en français)
python mapgab_savoir.py "F:\cartos\fichier.bin" --json    (rapport complet)
python mapgab_base.py importer "F:\definitions"           (ajoute tous les XDF/XML/A2L d'un dossier)
python mapgab_base.py chercher "F:\cartos\fichier.bin"    (définitions adaptées)
python mapgab_base.py stats
```
Depuis MapGab :
```python
from mapgab_savoir import analyser, resume_fr
import mapgab_base as B
r = analyser(chemin)                          # identité + cartes + définition trouvée
cx = B.connexion()
for c in B.chercher(open(chemin,'rb').read(), cx):
    for carte in B.cartes_de(cx, c["calib"], ["turbo_suralimentation"]):
        print(B.lire_carte(open(chemin,'rb').read(), carte))   # axes et valeurs physiques
```
**Pour que MapGab s'enrichisse seul :** chaque fois que tu récupères un XDF, un A2L/Damos ou un XML RomRaider/EcuFlash, dépose-le dans un dossier de définitions et lance `mapgab_base.py importer`. La base grossit, et tous les fichiers de ce logiciel seront ensuite reconnus.

## Ce qui a été vérifié
- **Correspondance** : sur 60 vrais fichiers .bin d'origine (BMW B58/N55/S58/MSS54, GM), 45 trouvent une définition et c'est la bonne dans environ 43 cas. Les 15 sans résultat sont surtout des lectures complètes de taille différente ou des logiciels absents de la base.
- **Identification** : les 46 fichiers de test OpenRemap des familles principales sont tous reconnus. Sur l'ensemble des 89 fichiers de test, environ 76 obtiennent la bonne famille ou le bon groupe. Ce sont des fichiers synthétiques.
- **Importeurs** : 204 fichiers XDF lus sur 237. Ceux qui manquent sont chiffrés ou vides.
- **Tests** : `tests/test_synth.py` et `tests/test_base.py` passent. Ils couvrent EDC16/EDC15/EDC17 synthétiques, le checksum EDC15, RomRaider, A2L, la lecture de cartes et un évaluateur d'équations sans exécution de code.

## Limites connues
- Le **checksum EDC15** n'a pas encore été vérifié sur un vrai fichier.
- Les **motifs ME7** n'ont pas été testés sur un vrai fichier ME7, faute d'exemple disponible.
- Les **définitions BMW** sont pour la plupart des définitions de calibration (fichiers de 4 Mo « MapSwitchBase ») : une lecture complète de 8 Mo n'y correspond pas directement.
- Il n'y a **pas de définitions publiques** trouvées ici pour PSA, Renault, Fiat/Alfa/Lancia, Ford, Mercedes, Toyota et Honda. Pour ces marques, MapGab s'appuie sur l'identification, la détection de structure et le classement, et s'enrichira avec les XDF/A2L que tu importeras.
- Les rôles en français sont déduits du nom de la carte. Environ 9 % restent en « divers ».

## Crédits et licences (usage personnel)
| Projet | Auteur | Licence |
|---|---|---|
| OpenRemap | v-arapidis | MIT |
| VAGEDCSuite | Dilemma | logiciel gratuit, source fournie |
| RomRaider SubaruDefs | RomRaider | définitions communautaires |
| NissanDefinitions | Pytrex | définitions communautaires |
| ecuflash-defs | OZVR4 | définitions communautaires |
| BMW-XDFs | dmacpro91 | définitions communautaires |
| MSS54-XDFs | Mbdrift | définitions communautaires |
| Engine-Tune-Repository | Snoman002 | définitions communautaires |
| LS_Based_Engine_Repository | BoredTruckOwner | définitions communautaires |
| SimosDefinitions | joeFischetti | définitions communautaires |
| me7-tools | nyetwurk / prj-tuning | aucune licence indiquée |

Les définitions communautaires sont fournies « à vos risques », comme leurs auteurs le précisent.
