# Bosch EDC16 (C8/C9/C39 – Fiat/Alfa/Lancia/Opel JTD)
- Cartes 16 bits, souvent little endian (C39) ; en-tête [nx][ny][axeX][axeY][données].
- Chaîne de couple : demande conducteur -> limiteur de couple (vs régime, pression atm) -> conversion couple->quantité (mg/cp) -> limiteur fumée (vs régime, débit air) -> durée d'injection (µs vs quantité, rail) -> SOI.
- Turbo : consigne pression (hPa vs régime/quantité), limiteur de consigne (vs régime/patm), SVBL (limite d'ouverture/coupure de sécurité) à relever un peu au-dessus de la nouvelle consigne max.
- Pression rail : consigne vs régime/quantité (bar ×10 ou ×0.1 MPa).
- Checksum : plusieurs blocs + checksum de moniteur ; à corriger dans WinOLS/ECM Titanium.
- Repères échelle courants : quantité 0.01 mg/cp, couple 0.1 Nm, pression 1 hPa ou 1 mbar, régime 1 tr/min.
