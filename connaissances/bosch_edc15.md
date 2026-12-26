# Bosch EDC15 (diesel, environ 1997–2006)
## Fichier
- Processeur Infineon C167 : octets rangés petit octet d'abord (little endian, Lo-Hi). Vérifié sur des EDC15C7 et par les profils de MapGab.
- Taille : 256 ou 512 Ko. Axes collés aux données : [nx][axe X][ny][axe Y][données].
## Logique
- Tout en quantité injectée (mg/coup), pas en couple : pédale → quantité → limiteur de couple exprimé en mg → limiteur de fumée (selon l'air) → durée d'injection.
- Stage 1 : pédale, limiteur de quantité par régime, limiteur de fumée, consigne turbo + limiteur + SVBL, durée ; rail si common rail (EDC15C), rien de tel sur pompe-injecteur (EDC15P).
- Attention : la même carte existe souvent en plusieurs exemplaires (banques de codes) ; il faut toutes les traiter.
