"""Garde « lecture seule » (repris d'AlfaLog ReadOnlyGuard) : seuls les services de lecture et
l'effacement des défauts (avec confirmation) peuvent partir vers le véhicule.
Bloqués : écriture, sécurité (seed/key), reset, pilotage d'actionneurs, routines, reprogrammation."""

# Liste blanche identique à AlfaLog (ReadOnlyGuard) — OBD 01 02 03 05 06 07 09 0A ; KWP/UDS 12 13 17 18 19 1A 21 22 3E 81 82
AUTORISES = {
    0x01: "OBD : données en direct", 0x02: "OBD : données figées", 0x03: "OBD : défauts mémorisés",
    0x05: "OBD : sondes lambda", 0x06: "OBD : résultats de tests", 0x07: "OBD : défauts en attente",
    0x09: "OBD : identification (VIN…)", 0x0A: "OBD : défauts permanents",
    0x12: "KWP : données figées", 0x13: "KWP : lecture des défauts (ancien)", 0x17: "KWP : statut des défauts",
    0x18: "KWP : lecture des défauts", 0x19: "UDS : lecture des défauts", 0x1A: "KWP : identification calculateur",
    0x21: "KWP : lecture par identifiant local", 0x22: "UDS : lecture par identifiant", 0x3E: "maintien de session",
    0x81: "KWP : ouverture de communication", 0x82: "KWP : fin de communication",
}
EFFACEMENT = {0x04: "OBD : effacement des défauts", 0x14: "KWP/UDS : effacement des défauts"}


class Refus(Exception):
    pass


def verifier(hexa: str, effacement_confirme=False):
    h = hexa.replace(" ", "")
    if not h or len(h) % 2:
        raise Refus("Trame invalide")
    sid = int(h[:2], 16)
    if sid in AUTORISES:
        return AUTORISES[sid]
    if sid == 0x10 and h[2:4].upper() == "81":
        return "session de diagnostic normale"
    if sid in EFFACEMENT:
        if not effacement_confirme:
            raise Refus("Effacement des défauts : confirmation requise")
        return EFFACEMENT[sid]
    raise Refus(f"Service 0x{sid:02X} bloqué : MapGab ne fait que lire et effacer les défauts (aucune écriture calculateur)")
