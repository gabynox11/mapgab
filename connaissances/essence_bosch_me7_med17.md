# Essence Bosch ME7 / MED9 / MED17 / MG1
## Logique (en charge, pas en quantité)
- Pédale (KFPED) → couple demandé → charge demandée (remplissage, en %) → papillon et turbo → injection et allumage.
- KFMIRL : charge nécessaire pour un couple demandé. KFMIOP : couple optimal pour une charge donnée. Ce sont deux cartes inverses l'une de l'autre : modifier l'une sans l'autre crée des interventions de couple (papillon qui se referme).
- LDRXN : charge maximale autorisée selon le régime ; c'est le plafond principal d'un ME7 turbo. LDRXNZK : même plafond quand il y a cliquetis.
- KFLDHBN : rapport de pression maxi du turbo. LDIATA : correction selon la température d'air. KFLDRL / KFLDIMX : pilotage de la wastegate (N75).
- KFZW / KFZW2 : avance de base. KFZWOP : avance optimale (sert au calcul du couple, ne pas la toucher pour « gagner »).
- LAMFA / KFLBTS : richesse à pleine charge et protection des composants (température d'échappement).
## Fichier
- ME7 : C167, petit octet d'abord ; beaucoup de cartes en 8 bits. MED9/ME9 : MPC5xx, gros octet d'abord. MED17 : TriCore, petit octet d'abord. MG1 : Aurix.
## Sécurité
- On surveille en log : cliquetis (corrections d'avance par cylindre), richesse, température d'air, température d'échappement, pression réelle/consigne. Corrections de plus de quelques degrés répétées : on retire de la charge ou de l'avance.
- L'indice d'octane compte : une carto réglée au 98 peut cliqueter au 95.
