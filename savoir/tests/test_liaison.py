"""Liaison avec la voiture, sur une fausse interface : vitesse, priorité des défauts sur le direct, effacement vérifié, refus expliqué."""
import sys
import tempfile
import time
import types
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]


def main():
    from faux_elm import FauxPort
    from mapgab.diag import constructeur as C, elm as E, gestion as G, garde
    ok, ko = 0, []

    def verifie(nom, v):
        nonlocal ok
        if v:
            ok += 1
        else:
            ko.append(nom); print("✗", nom)
    class Exc(Exception):
        pass
    garder = (E.serial, G.LIAISON, C.preparer, FauxPort.echelle)
    E.serial = types.SimpleNamespace(Serial=FauxPort, SerialException=Exc)
    C.preparer = lambda *a, **k: None
    FauxPort.echelle, dort = 0.1, time.sleep
    neuf = lambda: {"10": [(0x02, 0x37, 0x60), (0x13, 0x51, 0x60)], "20": [(0x50, 0x31, 0x60)], "58": []}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            G.LIAISON = Path(tmp) / "liaison.json"
            # --- OBD sur CAN ---
            FauxPort.bus, FauxPort.defauts, FauxPort.refus = "can", neuf(), 0
            d = G.Diagnostic(lambda *a: None)
            l, t = d.rapide("COM5", "obd", marque="PSA")
            verifie("un geste : connexion et lecture", [x["code"] for x in l] == ["P0237", "P1351"] and d.session is not None)
            verifie("première fois : recherche automatique du protocole", "ATSP0" in FauxPort.journal and G.liaison()["obd"] == "6")
            d.deconnecter()
            d.rapide("COM5", "obd", marque="PSA")
            verifie("fois suivante : protocole connu essayé en premier, les autres en secours", "ATSPA6" in FauxPort.journal and "ATSP0" not in FauxPort.journal)
            verifie("pas de remise à zéro longue", "ATZ" not in FauxPort.journal)
            dort(0.4)
            verifie("le direct tourne après la lecture", len(d.dernier) > 3)
            n = len(FauxPort.journal)
            d.defauts("PSA")
            i = FauxPort.journal.index("03", n)
            verifie("lecture des défauts : passe devant le direct", i - n <= 2)
            j = FauxPort.journal[i:FauxPort.journal.index("0A", i) + 1]
            verifie("aucune trame du direct au milieu de la lecture", j == ["03", "07", "0A"])
            avant = len(d.live); dort(0.5)
            verifie("le direct reprend tout seul", len(d.live) > avant)
            r = d.effacer_et_verifier("PSA")
            verifie("effacer puis relire", r["ok"] and r["restants"] == [])
            FauxPort.defauts, FauxPort.refus = neuf(), 0x22
            r = d.effacer_et_verifier("PSA")
            verifie("refus du calculateur : expliqué, rien n'est annoncé effacé", not r["ok"] and "moteur arrêté" in r["refus"] and len(r["restants"]) == 2)
            try:
                d.session.req("04"); verifie("effacement sans confirmation bloqué", False)
            except garde.Refus:
                verifie("effacement sans confirmation bloqué", True)
            d.deconnecter()
            # --- Fiat / Alfa en K-line ---
            FauxPort.bus, FauxPort.defauts, FauxPort.refus = "kwp", neuf(), 0
            dodo = []
            G.time.sleep = lambda s: (dodo.append(s), dort(min(s, 0.05)))[1]
            d = G.Diagnostic(lambda *a: None)
            l, _ = d.rapide("COM5", "fiat")
            verifie("K-line : lecture sans attendre 5,5 s", len(l) == 2 and max(dodo + [0]) < 5)
            m = d.scanner()
            verifie("modules trouvés et leurs protocoles gardés", G.liaison()["modules"] == {"10": 5, "20": 5, "58": 4} and sum(len(x["defauts"]) for x in m) == 3)
            n = len(FauxPort.journal)
            d.scanner()
            vus = {c[6:8] for c in FauxPort.journal[n:] if c.startswith("ATSH81")}
            verifie("scan suivant : seulement les modules connus", vus == {"10", "20", "58"})
            r = d.effacer_modules()
            verifie("effacer tous les modules en une passe", [(x["adresse"], x["ok"], len(x["restants"])) for x in r] == [("10", True, 0), ("20", True, 0)])
            verifie("la connexion moteur est rouverte ensuite", d.session is not None and d.defauts() == [])
            verifie("communication fermée proprement (82)", "82" in FauxPort.journal)
            d.deconnecter()
            # calculateur encore occupé par une ancienne session : attente normale, puis connexion
            G.time.sleep, dodo2 = dort, []
            from mapgab.diag import protocoles as PR
            vieux = PR.time.sleep
            PR.time.sleep = lambda s: (dodo2.append(s), dort(s * 0.1))[1]
            init = FauxPort.__init__
            def occupe(self, *a, **k):
                init(self, *a, **k); self.ouverts["10"] = time.time()
            FauxPort.__init__ = occupe
            try:
                d = G.Diagnostic(lambda *a: None)
                l, _ = d.rapide("COM5", "fiat")
                verifie("ancienne session encore ouverte : attend puis se connecte", 5.5 in dodo2 and d.session is not None)
            finally:
                FauxPort.__init__ = init; PR.time.sleep = vieux
                d.deconnecter()
        finally:
            E.serial, G.LIAISON, C.preparer, FauxPort.echelle = garder
            time.sleep = dort
    if ko:
        return 1
    print(f"{ok} contrôles de la liaison voiture : tout est bon")
    return 0


if __name__ == "__main__":
    sys.exit(main())
