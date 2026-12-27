"""Contrôles de la sûreté : écritures entières, reprise des modifications, sauvegarde et base abîmée."""
import json
import sqlite3
import sys
import tempfile
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
ok = ko = 0


def verifie(nom, cond):
    global ok, ko
    ok, ko = ok + bool(cond), ko + (not cond)
    if not cond:
        print("ÉCHEC :", nom)


def seance(base, nom="essai.bin"):
    return types.SimpleNamespace(verrou=threading.RLock(), base=base, travail=bytearray(base), journal=[], n_enregistre=0,
                                 nom=nom, stage_applique=None, n_stage=0)


def main():
    from mapgab import biblio, surete as SU
    vraie = SU.RACINE
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        SU.RACINE = r = t / "MapGab"
        try:
            # --- écritures
            f = r / "bibliotheque" / "a.json"
            f.parent.mkdir(parents=True)
            f.write_text('{"a": 1}', encoding="utf-8")
            verifie("écriture normale", json.loads(f.read_text(encoding="utf-8")) == {"a": 1})
            normal = SU._ecrire_normal

            def coupure(p, texte, *a, **k):
                normal(p, texte[:2], *a, **k)
                raise OSError("coupure")
            SU._ecrire_normal = coupure
            try:
                f.write_text('{"a": 2}', encoding="utf-8")
            except OSError:
                pass
            finally:
                SU._ecrire_normal = normal
            verifie("coupure pendant l'écriture : l'ancien fichier reste entier", json.loads(f.read_text(encoding="utf-8")) == {"a": 1})
            verifie("aucun reste d'écriture", not list(f.parent.glob("*.part")))
            ailleurs = t / "vm.txt"
            verifie("fichiers hors de MapGab non concernés", not SU._protege(ailleurs) and SU._protege(f))

            # --- reprise
            base = bytes(range(256)) * 64
            s = seance(base)
            b = SU.Brouillon(s); b.demarrer()
            b.tour(); b.tour()
            verifie("rien à sauver : rien d'écrit", not list(b.d.iterdir()))
            s.travail[10] = 99; s.journal.append({"carte": "Turbo", "max": 5})
            b.tour()
            verifie("modification en cours : attend qu'elle soit finie", not (b.d / "encours.json").exists())
            b.tour()
            verifie("modification copiée", (b.d / "encours.json").exists())
            b2 = SU.Brouillon(seance(base)); b2.demarrer()                     # MapGab relancé après un plantage
            a = b2.attente()
            verifie("proposée au démarrage", a and a["nom"] == "essai.bin" and a["modifs"] == 1)
            b2.tour(); b2.tour()
            verifie("ouvrir un fichier sans rien modifier ne l'efface pas", b2.attente() is not None)
            autre = b2.S.base; b2.S.base = b"x" * len(base)
            try:
                b2.reprendre(); verifie("autre fichier : refusé", False)
            except ValueError:
                verifie("autre fichier : refusé, et gardé", b2.attente() is not None)
            b2.S.base = autre
            verifie("reprise fidèle", b2.reprendre() == 1 and bytes(b2.S.travail) == bytes(s.travail) and b2.S.journal == s.journal)
            verifie("l'origine n'est pas touchée", b2.S.base == base)
            b2.tour(); b2.tour()
            verifie("reprise : de nouveau protégée", (b2.d / "encours.json").exists() and b2.attente() is None)
            b2.S.n_enregistre = 1; b2.tour()
            verifie("enregistrée : copie effacée", not list(b2.d.glob("encours*")))
            s.journal.append({"carte": "Rail"}); b.vu = b.ecrit = None; b.tour(); b.tour()
            next(b.d.glob("encours_*.bin")).write_bytes(b"abime")
            b3 = SU.Brouillon(seance(base)); b3.demarrer()
            verifie("copie abîmée : jamais proposée", b3.attente() is None)

            # --- sauvegarde et base abîmée
            db = r / "bibliotheque" / "index.db"
            c = sqlite3.connect(db); c.execute("PRAGMA journal_mode=WAL"); c.execute("CREATE TABLE t(x)")
            c.executemany("INSERT INTO t VALUES(?)", [(i,) for i in range(5000)]); c.commit()      # base ouverte, en service
            (r / "bibliotheque" / "voix_cache").mkdir(); (r / "bibliotheque" / "voix_cache" / "v.wav").write_bytes(b"0")
            (r / "publication_jeton.txt").write_bytes(b"secret")
            disque = t / "E"; disque.mkdir()
            for j in ("2026-01-01", "2026-01-02", "2026-01-03"):
                (disque / SU.NOM / j).mkdir(parents=True); (disque / SU.NOM / j / SU.COMPLETE).write_bytes(b"")
            d = SU.sauvegarder(disque, log=lambda *a: None)
            verifie("sauvegarde complète", d and (d / SU.COMPLETE).exists() and (d / "bibliotheque" / "a.json").exists())
            verifie("sans la voix ni les clés", not (d / "bibliotheque" / "voix_cache").exists() and not list(d.rglob("*jeton*")))
            verifie("trois jours gardés", [x.name for x in SU.sauvegardes(disque)] == [d.name, "2026-01-03", "2026-01-02"])
            verifie("une seule par jour", SU.sauvegarder(disque, log=lambda *a: None) is None)
            c.close()
            db.write_bytes(b"n'importe quoi" * 1000)
            vieux, etat = biblio.BASE, dict(biblio._SCHEMA_OK)
            vrai_disque, SU._disque = SU._disque, lambda: disque
            biblio.BASE, biblio._SCHEMA_OK["fait"] = db, False
            try:
                x = biblio._db()
                verifie("base abîmée : la sauvegarde la remplace", x.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 5000)
                verifie("la base abîmée est mise de côté", len(list(db.parent.glob("index_abimee_*.db"))) == 1)
                plan = str(x.execute("EXPLAIN QUERY PLAN SELECT COUNT(*) FROM etiquettes WHERE ecu='a'").fetchall())
                verifie("comptage par calculateur : index utilisé", "i_et_ecu" in plan)
                x.close()
            finally:
                biblio.BASE, SU._disque = vieux, vrai_disque
                biblio._SCHEMA_OK.update(etat)
        finally:
            SU.RACINE = vraie
    if ko:
        return 1
    print(f"{ok} contrôles de sûreté : tout est bon")
    return 0


if __name__ == "__main__":
    sys.exit(main())
