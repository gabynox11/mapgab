"""Bibliothèque du PC copiée sur le téléphone : copie exacte, reprise, nouveautés seulement, effacement, refus."""
import json
import os
import sqlite3
import sys
import tempfile
import zlib
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
os.environ["MAPGAB_MOBILE"] = json.dumps({"telephone": "essai", "version": "0", "code": 1})
from mapgab import biblio, lien_mobile as LM, pc_fichiers as PF, profils as P, replique as R  # noqa: E402

T = {"ok": 0, "ko": 0}


def dit(quoi, vrai):
    T["ok" if vrai else "ko"] += 1
    if not vrai:
        print("ÉCHEC :", quoi)


def refuse(f, *a):
    try:
        f(*a)
        return False
    except (ValueError, KeyError, zlib.error):
        return True


class Tel:
    """La liaison, sans réseau : les demandes du PC sont exécutées sur le « téléphone » (autres bases, même code)."""

    def __init__(self, vers_tel, vers_pc):
        self.vt, self.vp, self.blocs, self.coupe = vers_tel, vers_pc, [], None

    def demander(self, m, chemin, corps=None, brut=False):
        self.vt()
        try:
            r, _, q = chemin.partition("?")
            q = dict(x.split("=", 1) for x in q.split("&")) if q else {}
            if r == "/memoire_pc":
                return json.loads(json.dumps(R.etat_tel()))
            if r.endswith("proposer"):
                return R.proposer(corps["octets"])
            if r.endswith("debut"):
                return R.debut(corps["total"], corps["reste"], corps["octets"])
            if r.endswith("bloc"):
                if self.coupe is not None and len(self.blocs) >= self.coupe:
                    raise LM.LienErreur("téléphone injoignable (essai)")
                self.blocs.append(q["t"])
                return R.recevoir(q["t"], int(q["n"]), q["h"], corps)
            if r.endswith("fin"):
                return R.fin(corps["cles"])
        finally:
            self.vp()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    d = Path(d)

    def cote(n):
        def f():
            x = d / n
            (x / "donnees").mkdir(parents=True, exist_ok=True)
            biblio.BASE, biblio._SCHEMA_OK["fait"] = x / "index.db", False
            R.DONNEES, R.UNIVERSELLE, R.FICHE = x / "donnees", x / "donnees" / "s.db", x / "memoire_pc.json"
            R.DOCS = {"style_pro.json": x / "style_pro.json", "profils_pc.json": x / "profils_pc.json"}
            PF.DOSSIER, PF.OUVERTS = x / "pc", x / "pc" / "ouverts"
            R._cx.d = {}
        return f
    pc, tel = cote("pc"), cote("tel")
    fdef = d / "disque" / "Alfa é" / "déf.a2l"
    fdef.parent.mkdir(parents=True)
    fdef.write_bytes(b"definition " * 500)
    fbin = fdef.with_name("ref.bin")
    fbin.write_bytes(bytes(range(256)) * 20)

    def remplir():
        pc()
        db = biblio._db()
        db.executemany("INSERT INTO fichiers(id,chemin,taille,mtime,logiciel,ecu,est_ori) VALUES(?,?,?,?,?,?,?)",
                       [(i, f"F:\\Cartos\\été {i}.bin", 10, 1.5, "1037", f"EDC{i % 7}", 1) for i in range(1, 6001)])
        db.execute("INSERT INTO etiquettes(logiciel,ecu,famille,nom,role,offset,nx,ny,donnees) VALUES('1037','EDC16','EDC16','é','turbo_max',16,2,2,?)", (b"\x00\xff\x01",))
        db.execute("INSERT INTO descripteurs VALUES(?,?,?,?,?,?,?,?)", (str(fdef), 1.0, 9, "A2L", "", str(fbin), "1037", 0))
        db.execute("INSERT INTO paires VALUES(1,1,2,3)")
        db.commit()
        db.close()
        R._schema_universel()
        u = sqlite3.connect(R.UNIVERSELLE)
        u.execute("INSERT INTO calibrations(id,source,fichier,rom_id) VALUES(1,'xdf','a','b')")
        u.executemany("INSERT INTO cartes(calib,nom,adresse) VALUES(1,?,?)", [(f"c{i}", i) for i in range(45000)])
        u.commit()
        u.close()
        (d / "pc" / "style_pro.json").write_text('{"a": 1}')
    remplir()
    P.PROFILS_INTEGRES.clear()
    P.PROFILS_INTEGRES["essai1"] = {"nom": "x", "cartes": {"consigne_rail": "0x10"}, "moteur": {}}
    t = Tel(tel, pc)
    tel()
    db = biblio._db()                                   # ce que le téléphone avait appris seul
    db.execute("INSERT INTO fichiers(id,chemin) VALUES(1,'/telephone/x.bin')")
    db.commit()
    db.close()
    pc()
    dit("rien n'est envoyé sans l'accord", R.envoyer(t, lambda *a: None) is False and not t.blocs)
    tel()
    dit("la proposition s'affiche avec sa taille", R.ecran()["accord"] is None and R.ecran()["octets"] > 1000)
    dit("réception refusée sans accord", refuse(R.debut, 1, 1, 0))
    R.decider(True)
    pc()
    t.coupe = 3
    try:
        R.envoyer(t, lambda *a: None)
        coupe = False
    except LM.LienErreur:
        coupe = True
    tel()
    dit("coupure en route : ce qui est reçu est gardé", coupe and len(R.blocs_recus()) == 3 and not R.installee())
    pc()
    t.coupe = None
    dit("reprise jusqu'au bout", R.envoyer(t, lambda *a: None) is True and len(t.blocs) > 3)

    def tout(cote_):
        cote_()
        out = {}
        for b in ("bib", "uni"):
            c = R._connexion(b)
            for x in R.TABLES:
                if x.startswith(b + ".") and R._colonnes(c, x.split(".")[1]):
                    out[x] = c.execute(f'SELECT rowid, * FROM "{x.split(".")[1]}" ORDER BY rowid').fetchall()
            c.close()
        return json.loads(json.dumps({k: v for k, v in out.items() if v}, default=lambda b: b.hex()).replace("\\\\", "/"))
    dit("les deux mémoires sont identiques", tout(pc) == tout(tel))
    tel()
    dit("compteurs du PC", biblio.etat["fichiers"] == 6000 and biblio.etat["calculateurs"] == 7 and R.installee())
    dit("petits fichiers de référence reçus", (d / "tel" / "style_pro.json").read_text() == '{"a": 1}')
    P.PROFILS_INTEGRES.clear()
    R.au_demarrage()
    dit("profils propres au PC repris au démarrage", P.PROFILS_INTEGRES.get("essai1", {}).get("cartes") == {"consigne_rail": "0x10"})
    vrai = fdef.read_bytes()
    fdef.rename(fdef.with_name("ailleurs.a2l"))          # comme sur un vrai téléphone : le chemin du PC n'existe pas
    dit("définition du PC lisible sur le téléphone", PF.present(str(fdef)) and PF.trouver(str(fdef)).read_bytes() == vrai and PF.trouver(str(fdef)).name == "déf.a2l")
    dit("même clé pour un chemin Windows", PF.cle("F:\\a\\b.bin") == PF.cle("F:/a/b.bin"))
    pc()
    R.PC.update(inv=None)
    t.blocs.clear()
    R.envoyer(t, lambda *a: None)
    tel()
    dit("disque débranché : le téléphone garde sa définition", PF.present(str(fdef)) and not t.blocs)
    pc()
    fdef.with_name("ailleurs.a2l").rename(fdef)
    db = biblio._db()
    db.execute("INSERT INTO fichiers(id,chemin,ecu) VALUES(6001,'F:\\neuf.bin','EDC1')")
    db.execute("DELETE FROM paires")
    db.commit()
    db.close()
    R.PC.update(inv=None)
    t.blocs.clear()
    R.envoyer(t, lambda *a: None)
    dit("ensuite, seules les nouveautés partent", t.blocs == ["bib.fichiers"])
    dit("toujours identiques après ajout et suppression", tout(pc) == tout(tel))
    u = sqlite3.connect(R.UNIVERSELLE)                   # accident sur le PC : sa base s'est presque vidée
    db = biblio._db()
    db.execute("INSERT INTO comparaisons VALUES(1,2,'x')")
    db.commit()
    db.close()
    vieux_t = dict(R.TABLES)
    R.TABLES["bib.fichiers"] = (50, ("chemin",))          # beaucoup de petits blocs, pour l'essai
    R.PC.update(inv=None)
    R.envoyer(t, lambda *a: None)
    u.execute("DELETE FROM cartes")
    u.commit()
    u.close()
    db = biblio._db()
    db.execute("DELETE FROM fichiers WHERE id>50")
    db.commit()
    db.close()
    R.PC.update(inv=None)
    dits = []
    R.envoyer(t, lambda x, *a: dits.append(x))
    tel()
    dit("une base du PC qui fond d'un coup n'efface rien sur le téléphone", biblio._db().execute("SELECT COUNT(*) FROM fichiers").fetchone()[0] == 6001
        and any("rien n'est effacé" in x for x in dits))
    R.TABLES.update(vieux_t)
    ligne = zlib.compress(json.dumps({"cols": ["chemin"], "rows": [[999999, "x"]]}).encode())
    dit("ligne hors du bloc refusée", refuse(R.recevoir, "bib.fichiers", 0, "h", ligne))
    dit("table inconnue refusée", refuse(R.recevoir, "bib.meta", 0, "h", ligne))
    dit("colonne piégée refusée", refuse(R.recevoir, "bib.fichiers", 0, "h", zlib.compress(json.dumps({"cols": ['x") --'], "rows": []}).encode())))
    dit("fichier sous un faux nom refusé", refuse(PF.ranger, "0" * 20, PF.emballer(fdef)))
    dit("le téléphone n'apprend plus de son côté", biblio._memoire_du_pc())
    R.effacer()
    dit("effacer rend la place", not R.installee() and not PF.DOSSIER.exists() and R.UNIVERSELLE.stat().st_size < 200_000 and biblio.etat["fichiers"] == 0)
    v = d / "appli"                                      # base reçue à l'ancien endroit : déplacée hors des fichiers de l'appli
    (v / "savoir" / "donnees").mkdir(parents=True)
    (v / "savoir" / "donnees" / "mapgab_savoir.db").write_bytes(b"base")
    PF.DOSSIER = v / "bibliotheque" / "pc"
    PF.demenager()
    dit("un examen passé sur le PC ne déplace jamais sa base", (v / "savoir" / "donnees" / "mapgab_savoir.db").exists())
    (v / ".version_mobile").write_text("1")
    PF.demenager()
    dit("base universelle à l'abri des mises à jour de l'appli", (v / "bibliotheque" / "savoir" / "mapgab_savoir.db").read_bytes() == b"base"
        and not (v / "savoir" / "donnees" / "mapgab_savoir.db").exists())
    (v / "savoir" / "donnees" / "mapgab_savoir.db").write_bytes(b"x")
    PF.MOBILE = False
    PF.demenager()
    dit("PC : base déplacée par erreur remise à sa place", (v / "savoir" / "donnees" / "mapgab_savoir.db").read_bytes() == b"base"
        and not (v / "bibliotheque" / "savoir" / "mapgab_savoir.db").exists())
    PF.MOBILE = True
    p = d / "p.json"
    p.write_text(json.dumps({"nom": "x", "cartes": {"limiteur_fumee": ["0x10"], "consigne_turbo": "0x20"}}))
    r = json.loads(LM.reunir_profils(p, json.dumps({"nom": "y", "cartes": {"limiteur_fumee": ["0x10", "0x30"], "consigne_rail": "0x40"}}).encode()))
    dit("profil complété des deux côtés : rien ne se perd", r["cartes"] == {"limiteur_fumee": ["0x10", "0x30"], "consigne_turbo": "0x20", "consigne_rail": "0x40"})
    R._cx.d = {}
    q = {"cartes": {"consigne_rail": "0x10", "limiteur_fumee": ["0x20", "0x30"]}, "auto": {"consigne_rail": ["0x10"], "limiteur_fumee": ["0x30"]}}
    dit("une supposition n'est pas enregistrée comme une certitude", P.sans_suppositions(q) == {"cartes": {"limiteur_fumee": ["0x20"]}})
    P.confirmer(q, "consigne_rail")
    P.confirmer(q, "limiteur_fumee", 0x30)
    dit("confirmée par un log, elle l'est", P.sans_suppositions(q)["cartes"] == q["cartes"] and not q["auto"])

print(f"{T['ok']}/{T['ok'] + T['ko']} réussis")
sys.exit(1 if T["ko"] else 0)
