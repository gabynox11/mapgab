"""Examen de la lecture d'écran des VM (sans VM, sans Windows) : python savoir/tests/test_ecran.py"""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mapgab import attente, ecm, ocr  # noqa: E402

L = lambda x, y, t: {"x": x, "y": y, "t": t, "mots": [[x, m] for m in t.split()]}


def main():
    ko, n = [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)

    # 1) un raté de Windows ne vaut que pour une image : à la suivante, Windows est repris
    vrais, etat = dict(ocr.MOTEURS), dict(ocr.ETAT)
    panne, appels, dits = [True], [], []

    def windows(*a):
        appels.append("windows")
        if panne[0]:
            raise subprocess.TimeoutExpired("powershell", 60)
        return [L(1, 1, "bon")]

    def secours(*a):
        appels.append("tesseract")
        return [L(1, 1, "b0n")]
    ocr.MOTEURS.update(windows=windows, tesseract=secours)
    ocr.ETAT.update(moteur=None, erreurs={}, rates=0, pause=0.0, sans_windows=False, secours=0.0, dit=0.0)
    avertir, ocr.AVERTIR = ocr.AVERTIR, dits.append
    try:
        verifie("raté : l'outil de secours lit l'image", ocr._essayer("x", 0, 0, 1)[0]["t"] == "b0n")
        verifie("raté : l'utilisateur est prévenu clairement", len(dits) == 1 and "mode performance" in dits[0])
        verifie("raté : message disponible pour l'erreur finale", bool(ocr.message()))
        panne[0] = False
        verifie("image suivante : Windows est repris", ocr._essayer("x", 0, 0, 1)[0]["t"] == "bon")
        panne[0] = True
        ocr._essayer("x", 0, 0, 1), ocr._essayer("x", 0, 0, 1)
        appels.clear()
        ocr._essayer("x", 0, 0, 1)
        verifie("deux ratés de suite : courte pause de Windows", appels == ["tesseract"])
        ocr.ETAT["pause"], panne[0] = time.time() - 1, False
        verifie("après la pause : Windows est repris", ocr._essayer("x", 0, 0, 1)[0]["t"] == "bon")
        verifie("pas de répétition du message", len(dits) == 1)

        def absent(*a):
            raise ocr.OcrIndisponible("aucune langue OCR installee dans Windows")
        ocr.MOTEURS["windows"] = absent
        ocr._essayer("x", 0, 0, 1)
        verifie("Windows sans OCR : secours gardé, sans message inutile", ocr.ETAT["sans_windows"] and ocr.message() == "")
    finally:
        ocr.MOTEURS.clear(), ocr.MOTEURS.update(vrais)
        ocr.ETAT.clear(), ocr.ETAT.update(etat)
        ocr.AVERTIR = avertir

    # 2) l'icône d'ECM, bien lue ou mal lue ; jamais le dossier du même nom ni un autre fichier
    dossier = [L(6, 195, "Ecm titanium"), L(20, 207, "1.61")]
    bon = dossier + [L(86, 195, "Shortcut to"), L(93, 207, "Titanium"), L(385, 195, "Q2EDC16C9")]
    mal = [L(6, 195, "ECeanicn) Q2EDC16CS'"), L(86, 194, "Shi ut to"), L(93, 207, "Titanium =")]     # lu le 27/12/2026
    for nom, l in (("bien lue", bon), ("mal lue", mal)):
        i = ecm.icone_ecm(l)
        verifie(f"icône {nom}", i is not None and abs(i["x"] - 86) <= 12 and abs(i["y"] - 194) <= 2)
        verifie(f"icône {nom} : bureau reconnu", ecm._etat(None, l) == "bureau")
    verifie("le dossier « Ecm titanium 1.61 » n'est pas l'icône", ecm.icone_ecm(dossier) is None)
    verifie("rien à cliquer sur un écran quelconque", ecm.icone_ecm([L(5, 5, "Parcourir Base"), L(5, 20, "Annuler")]) is None)
    verifie("ECM ouvert reste reconnu", ecm._etat(None, [L(5, 5, "Alientech ECM Titanium 1.61"), L(5, 20, "Parcourez")]) == "principal")

    class Vm:
        vnc = True

        def __init__(self):
            self.f = []

        def clic(self, x, y, double=False):
            self.f.append("double" if double else "clic")

        def touche(self, k):
            self.f.append(k)
    faits = []
    for essai in (1, 2, 3):
        v = Vm()
        ecm._ouvrir_icone(v, 10, 10, essai)
        faits.append(v.f)
    verifie("icône seulement sélectionnée : le 2e essai valide par Entrée", faits == [["double"], ["clic", "{ENTER}"], ["double"]])

    # 3) les coupures d'image ne mangent pas le délai, mais il y a toujours une fin
    d = attente.Delai(0.2, 0.6)
    time.sleep(0.25)
    verifie("délai normal écoulé", not d.reste())
    d = attente.Delai(0.2, 0.6)
    time.sleep(0.25)
    attente.ajouter(0.2)
    verifie("coupure non comptée", d.reste())
    attente.ajouter(100)
    time.sleep(0.4)
    verifie("maximum absolu respecté", not d.reste())
    print("\n".join("✗ " + x for x in ko) or f"{n} contrôles de lecture d'écran : tout est bon")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
