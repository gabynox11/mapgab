# Logique de cartographie par génération (toutes marques)
Diesel EDC15 : tout en quantité injectée (mg/coup). EDC16 et plus récent : en couple. Chaîne : volonté conducteur → limiteurs
de couple → conversion couple/quantité → limiteur de fumée → durée d'injection, avec pression rail et pression turbo.
Essence Bosch ME7/MED : KFPED → KFMIOP/KFMIRL → charge demandée → LDRXN → régulation turbo → avance (KFZW) et richesse.
Japonaises (Subaru/Mitsubishi/Nissan) : carburant de base charge × régime (Primary Open Loop Fueling), avance de base et
de cliquetis (IAM), consigne turbo + rapport cyclique wastegate (WGDC), limiteurs boost / régime / vitesse.
GM (P59/P01/E38) : VE table, avance charge × régime (High/Low octane), PE (enrichissement), MAF, limiteurs.
Un stage modifie un ensemble cohérent (demande → limiteurs → exécution), jamais une carte isolée.
Sécurité : checksum toujours vérifié (WinOLS / ECM) ; définition trouvée par la structure (score < 0,9) à confirmer ;
signaler les limiteurs et proposer des logs pour valider.
