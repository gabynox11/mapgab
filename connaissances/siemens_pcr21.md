# Siemens/Continental PCR2.1 (VAG 1.6/2.0 TDI CR)
- Fichiers souvent big endian, axes parfois partagés (non collés aux données) : la détection automatique peut en rater.
- Familles : limiteur couple (vs régime), demande conducteur, quantité -> couple, limiteur fumée/lambda, consigne turbo, SVBL, rail.
- Lecture OBD souvent partielle : vérifier que la zone data est complète avant analyse.
- Checksum à corriger avec l'outil d'écriture.
