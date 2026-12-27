"""Contrôles de l'historique des défauts par voiture et du journal daté."""
import datetime as dt
import re
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
ok = ko = 0


def verifie(nom, cond):
    global ok, ko
    ok, ko = ok + bool(cond), ko + (not cond)
    if not cond:
        print("ÉCHEC :", nom)


def main():
    from mapgab import journal as J
    from mapgab.diag import historique as H
    vrai = H.FICHIER
    with tempfile.TemporaryDirectory() as t:
        H.FICHIER = Path(t) / "h.json"
        try:
            d0 = dt.datetime(2026, 12, 1, 10, 0)
            j = lambda n, m=0: d0 + dt.timedelta(days=n, minutes=m)
            c = lambda *l, s="mémorisé": [{"code": x, "statut": s, "libelle": "l" + x} for x in l]
            golf, alfa = {"VIN": "ZAR93700005123456"}, {"materiel": "0281015228", "code": "A1"}
            n = lambda i, g, l, q, mod="moteur", **k: H.noter(i, "obd", "", mod, g, l, quand=q, **k)
            verifie("rien au départ", H.voir()["voitures"] == [])
            verifie("première lecture : aucune affirmation", n(golf, "lecture", c("P0299"), j(0)) == {})
            r = n(golf, "lecture", c("P0299"), j(0, 3))
            verifie("relu tout de suite : pas de nouvelle ligne", r == {} and len(H.voir()["passages"]) == 1)
            r = n(golf, "lecture", c("P0299", "P0401"), j(1))
            verifie("déjà vu / nouveau", r["P0299"]["genre"] == "connu" and r["P0401"]["genre"] == "nouveau")
            verifie("effacement sans reste", n(golf, "effacement", [], j(1, 1)) == {})
            verifie("lecture vide", n(golf, "lecture", [], j(1, 2)) == {})
            r = n(golf, "lecture", c("P0299"), j(3))
            verifie("revenu après effacement, avec la date", r["P0299"]["genre"] == "revenu" and "02/12/2026" in r["P0299"]["texte"])
            verifie("l'autre voiture n'est pas mélangée", n(alfa, "lecture", c("P0299"), j(3)) == {})
            verifie("deux voitures, la dernière branchée d'abord", [v["nom"][:4] for v in H.voir()["voitures"]].count("Fiat") == 1 and "0281015228" in H.voir()["nom"])
            r = n(alfa, "effacement", c("P0299"), j(3, 1))
            verifie("revenu aussitôt", "aussitôt" in r["P0299"]["texte"])
            verifie("effacement refusé : rien d'affirmé", n(alfa, "effacement", c("P0299"), j(3, 2), ok=False) == {})
            verifie("modules séparés", n(alfa, "lecture", c("P0299"), j(4), mod="ABS") == {})
            v = H.voir("VIN:" + golf["VIN"])
            verifie("codes qui reviennent", [(x["code"], x["fois"]) for x in v["reviennent"]] == [("P0299", 1)])
            verifie("refus non compté comme effacement", [(x["code"], x["fois"]) for x in H.voir()["reviennent"]] == [("P0299", 1)])
            n(golf, "lecture", c("P0420", s="permanent"), j(5)); n(golf, "effacement", c("P0420", s="permanent"), j(5, 1))
            r = n(golf, "lecture", c("P0420", s="permanent"), j(6))
            verifie("code permanent : pas annoncé comme revenu", r["P0420"]["genre"] == "permanent" and "P0420" not in [x["code"] for x in H.voir("VIN:" + golf["VIN"])["reviennent"]])
            verifie("voiture sans identité : rien d'affirmé", n({}, "lecture", c("P1"), j(7)) == {} and n({}, "lecture", c("P1"), j(8)) == {})
            verifie("démo jamais notée", H.noter(golf, "demo", "", "moteur", "lecture", c("P0001")) == {} and len(H.voir()["voitures"]) == 3)
            # la même voiture lue de deux façons : un même nom les réunit, et la suite y va toute seule
            verifie("nommer", H.nommer("VIN:" + golf["VIN"], "Ma voiture") == "VIN:" + golf["VIN"])
            k = H.nommer("ECU:0281015228|A1", "ma voiture")
            verifie("même nom : réunies", k == "VIN:" + golf["VIN"] and len(H.voir()["voitures"]) == 2)
            avant = len(H.voir(k)["passages"]); n(alfa, "lecture", c("P0238"), j(9))
            verifie("la suite va dans la fiche réunie", len(H.voir(k)["passages"]) == avant + 1)
            H.oublier(k)
            verifie("oublier", len(H.voir()["voitures"]) == 1)
            H.FICHIER.write_text("{", encoding="utf-8")
            verifie("fichier abîmé : repart sans bloquer", H.voir()["voitures"] == [] and n(golf, "lecture", [], j(9)) == {})
        finally:
            H.FICHIER = vrai
        # --- journal
        f = Path(t) / "mapgab.log"
        f.write_bytes(b"x" * (J.LIMITE + 1))
        g = J.Journal(f)
        verifie("journal trop gros : mis de côté", f.stat().st_size == 0 and (Path(t) / "mapgab.ancien.log").exists())
        print("bonjour", 3, file=g)
        try:
            1 / 0
        except ZeroDivisionError:
            import traceback; traceback.print_exc(file=g)
        l = f.read_text(encoding="utf-8").splitlines()
        date = re.compile(r"^\d\d/\d\d/\d{4} \d\d:\d\d:\d\d  ")
        verifie("ligne datée", date.match(l[0]) and l[0].endswith("bonjour 3"))
        verifie("erreur datée au début et à la fin, détail intact", date.match(l[1]) and l[2].startswith("  File") and date.match(l[-1]) and "ZeroDivisionError" in l[-1])
        fils = [threading.Thread(target=lambda i=i: [print("fil", i, "ligne", k, file=g) for k in range(200)]) for i in range(4)]
        [x.start() for x in fils]; [x.join() for x in fils]
        verifie("plusieurs travaux à la fois : lignes jamais mélangées", all(re.search(r"  fil \d ligne \d+$", x) for x in f.read_text(encoding="utf-8").splitlines()[len(l):]))
        g.f.close()
    if ko:
        return 1
    print(f"{ok} contrôles de l'historique et du journal : tout est bon")
    return 0


if __name__ == "__main__":
    sys.exit(main())
