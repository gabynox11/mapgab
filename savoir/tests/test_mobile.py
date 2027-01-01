"""Lien PC ↔ téléphone, APK et porte d'entrée du téléphone. Sans réseau extérieur : tout se passe sur cette machine."""
import hashlib
import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))
from mapgab import lien_mobile as LM, apk  # noqa: E402

ok = n = 0


def dit(nom, vrai):
    global ok, n
    n += 1
    ok += bool(vrai)
    if not vrai:
        print("RATÉ :", nom)


def refuse(f, *a):
    try:
        f(*a)
        return False
    except Exception:  # noqa
        return True


T = Path(tempfile.mkdtemp())
LM.RACINE, LM.BIB = T, T / "bibliotheque"
LM.LIEN_F, LM.TELS_F = LM.BIB / "lien_pc.json", LM.BIB / "telephones.json"
LM.CERT_F, LM.SECRET_F = LM.BIB / "c.pem", LM.BIB / "s.pem"
LM._journal[0] = lambda *a, **k: None

# ---- chemins : rien ne sort des dossiers prévus
for bon in ("fichiers/origine/a.bin", "logs/20261231 essai.csv", "profils/x.json", "fichiers/Alfa Romeo/GT/été (1).ori",
            "fichiers/origine/q2", "fichiers/origine/530-830.OR1", "fichiers/origine/ptORIG.Bin114-679"):
    dit(bon, not refuse(LM.chemin_sur, bon))
for mauvais in ("../a.bin", "fichiers/../mapgab/a.json", "fichiers/../../a.bin", "/etc/a.csv", "fichiers\\a.bin", "mapgab/serveur.py", "fichiers/a.py",
                "fichiers/a.exe", "fichiers/a.bin.LNK", "logs/q2", "fichiers/a.bat", "bibliotheque/telephones.json", "fichiers/.cache/a.bin", "fichiers/a.bin:x.bin", "fichiers/con.bin",
                "fichiers/", "", None, "signature_cle.txt", "logs/a.csv\x00.bin", "fichiers/a /b.bin", "publication_jeton.txt"):
    dit(f"refus {mauvais!r}", refuse(LM.chemin_sur, mauvais))
try:
    (T / "fichiers").mkdir()
    (T / "ailleurs").mkdir()
    os.symlink(T / "ailleurs", T / "fichiers" / "lien")
    dit("raccourci vers l'extérieur", refuse(LM.chemin_sur, "fichiers/lien/a.bin"))
    os.unlink(T / "fichiers" / "lien")
except (OSError, NotImplementedError):              # Windows sans droit de créer un raccourci
    pass

# ---- réception : jamais de perte
a, b = b"A" * 100, b"B" * 100
e = lambda x: hashlib.sha256(x).hexdigest()  # noqa: E731
LM.recevoir("fichiers/x.bin", a, e(a))
LM.recevoir("fichiers/x.bin", b, e(b))
gardes = list((T / "sauvegardes" / "synchro").rglob("x.bin"))
dit("ancienne version gardée", len(gardes) == 1 and gardes[0].read_bytes() == a)
dit("fichier abîmé refusé", refuse(LM.recevoir, "fichiers/x.bin", a, e(b)) and (T / "fichiers/x.bin").read_bytes() == b)

# ---- codes
c = LM.nouveau_code()
dit("code de 12 signes", len(LM._normal(c)) == 12 and LM._normal(c.lower().replace("-", " ")) == LM._normal(c))
dit("preuve liée au certificat", LM._preuve(LM._cle(c, "a"), "pc", "a", "1") != LM._preuve(LM._cle(c, "b"), "pc", "b", "1"))
dit("preuves PC et téléphone différentes", LM._preuve(LM._cle(c, "a"), "pc", "a", "1") != LM._preuve(LM._cle(c, "a"), "tel", "a", "1"))


# ---- échange : un faux téléphone en mémoire
class Tel:
    def __init__(self):
        self.f, self.b, self.t, self.m = {}, {}, {}, {}

    def demander(self, m, chemin, corps=None, brut=False):
        from urllib.parse import parse_qs, urlparse
        q = {k: v[0] for k, v in parse_qs(urlparse(chemin).query).items()}
        if chemin == "/deplacer":
            if corps["de"] in self.f and corps["vers"] not in self.f:
                self.f[corps["vers"]] = self.f.pop(corps["de"])
                return {"ok": True}
            return {"ok": False}
        if chemin == "/savoir":
            return {"fichiers": {k: [e(v), self.t.get(k, 0)] for k, v in self.b.items()}, "memoires": {n: LM._canon(self.m.get(n, {})) for n in LM.FUSION}}
        if chemin == "/memoire":
            if LM._canon(self.m.get(corps["nom"], {})) != corps["attendu"]:
                return {"ok": False}
            self.m[corps["nom"]] = corps["contenu"]
            return {"ok": True}
        if chemin.startswith("/memoire?"):
            return self.m.get(q["nom"], {})
        if q.get("p", "").startswith("bibliotheque/"):
            if m == "GET":
                return self.b[q["p"]]
            self.b[q["p"]] = corps
            return
        if chemin == "/liste":
            return {k: e(v) for k, v in self.f.items()}
        if m == "GET":
            return self.f[q["p"]]
        self.f[q["p"]] = corps


def poser(rel, o):
    p = T / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(o)
    vieux = time.time() - 60
    os.utime(p, (vieux, vieux))
    LM._EMPREINTES.clear()


def tour():
    for p in T.rglob("*.*"):                        # les fichiers reçus à l'instant comptent aussi
        if p.is_file():
            os.utime(p, (time.time() - 60,) * 2)
    LM._EMPREINTES.clear()
    return LM.synchroniser(tel, "essai")


tel = Tel()
tel.f["logs/route.csv"] = b"t;v\n1;2\n"
r, v = tour()
dit("premier échange dans les deux sens", r == ["logs/route.csv"] and v == ["fichiers/x.bin"])
dit("rien à refaire", tour() == ([], []))
poser("fichiers/x.bin", b"C" * 50)
dit("modifié sur le PC : envoyé", tour() == ([], ["fichiers/x.bin"]) and tel.f["fichiers/x.bin"] == b"C" * 50)
tel.f["fichiers/x.bin"] = b"D" * 50
dit("modifié sur le téléphone : reçu", tour()[0] == ["fichiers/x.bin"] and (T / "fichiers/x.bin").read_bytes() == b"D" * 50)
poser("fichiers/x.bin", b"E" * 50)
tel.f["fichiers/x.bin"] = b"F" * 50
r, v = tour()
dit("modifié des deux côtés : deux versions", r == ["fichiers/x (téléphone).bin"] and (T / "fichiers/x.bin").read_bytes() == b"E" * 50
    and (T / "fichiers/x (téléphone).bin").read_bytes() == b"F" * 50)
tour()
dit("conflit dit une seule fois", tour() == ([], []))
del tel.f["logs/route.csv"]
dit("effacé sur le téléphone : rien d'effacé ici, rien de renvoyé", tour() == ([], []) and (T / "logs/route.csv").exists())
tel.f["../../mapgab/serveur.py"] = b"x"
tel.f["fichiers/virus.exe"] = b"x"
dit("fichier interdit proposé par le téléphone : refusé", tour() == ([], []) and not (T / "fichiers/virus.exe").exists())

# ---- fichier rangé ailleurs d'un côté
tel = Tel()
LM.BIB.joinpath("synchro_essai.json").unlink()
for p in list((T / "fichiers").rglob("*.bin")):
    p.unlink()
poser("fichiers/origine/q2", b"Q" * 40)
tour()
(T / "fichiers/modifiees").mkdir(exist_ok=True)
os.replace(T / "fichiers/origine/q2", T / "fichiers/modifiees/q2")
tour()
dit("rangé pareil sur le téléphone", "fichiers/modifiees/q2" in tel.f and "fichiers/origine/q2" not in tel.f)
tel.f["fichiers/origine/q2"] = tel.f.pop("fichiers/modifiees/q2")
tour()
dit("rangé pareil sur le PC", (T / "fichiers/origine/q2").exists() and not (T / "fichiers/modifiees/q2").exists())

# ---- savoir : relevés, essais, mémoires fusionnées
for mauvais in ("bibliotheque/winols/reglages.json", "bibliotheque/telephones.json", "bibliotheque/lien_secret.pem", "bibliotheque/ecm/../ia.json",
                "bibliotheque/winols/a.py", "bibliotheque/config.json", "bibliotheque/winols_vm/reglages.json", "bibliotheque/index.db"):
    dit(f"refus {mauvais}", refuse(LM.chemin_sur, mauvais))
poser("bibliotheque/winols/1037_a.json", b'{"cartes": 1}')
tel.b["bibliotheque/essais/x__turbo.json"], tel.t["bibliotheque/essais/x__turbo.json"] = b'{"ok": 1}', 5
P = lambda j: {"date": f"2026-12-{j:02d}T10:00:00", "genre": "lecture", "codes": []}  # noqa: E731
H = "historique_defauts.json"
LM._ecrire(LM.BIB / H, {"voitures": {"A": {"nom": "Alfa", "passages": [P(1), P(3)]}, "Z": {"nom": "Z", "passages": [P(1)]}}, "alias": {}})
tel.m[H] = {"voitures": {"A": {"nom": "Alfa", "passages": [P(2)]}, "B": {"nom": "Golf", "passages": [P(4)]}}, "alias": {}}
LM.synchroniser_savoir(tel, "essai")
h = LM.memoire(H)
dit("relevé envoyé, essai reçu", "bibliotheque/winols/1037_a.json" in tel.b and (LM.BIB / "essais/x__turbo.json").exists())
dit("historiques réunis et dans l'ordre", [p["date"][8:10] for p in h["voitures"]["A"]["passages"]] == ["01", "02", "03"] and "B" in h["voitures"] and tel.m[H] == h)
dit("savoir : rien à refaire", LM.synchroniser_savoir(tel, "essai") == 0)
del tel.m[H]["voitures"]["Z"]
tel.m[H]["voitures"]["B"]["passages"].append(P(5))
LM.synchroniser_savoir(tel, "essai")
h = LM.memoire(H)
dit("voiture oubliée d'un côté : oubliée des deux", "Z" not in h["voitures"] and len(h["voitures"]["B"]["passages"]) == 2)
LM._ecrire(LM.BIB / "vehicules.json", {"q2": {"marque": "Alfa"}})
LM.synchroniser_savoir(tel, "essai")
tel.m["vehicules.json"] = {"golf": {"marque": "VW"}}
LM.synchroniser_savoir(tel, "essai")
dit("véhicules : jamais perdus", set(LM.memoire("vehicules.json")) == {"q2", "golf"} and LM.memoire("vehicules.json") == tel.m["vehicules.json"])
dit("mémoire changée entre-temps : pas écrasée", LM.ecrire_memoire("vehicules.json", {}, "vieux") is False and len(LM.memoire("vehicules.json")) == 2)

# ---- vraie liaison chiffrée (si « cryptography » est là : c'est le cas dans le téléphone)
try:
    import cryptography  # noqa: F401
    vrai = True
except ImportError:
    vrai = False
if vrai:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = LM.demarrer_telephone(port, "127.0.0.1")
    LM._journal[0] = lambda *a, **k: None
    fin = time.time() + 20
    while not srv.started and time.time() < fin:
        time.sleep(0.05)
    LM.MOBILE = True
    code = LM.donner_code()["code"]
    LM.MOBILE = False
    LM.appeler = lambda *a, **k: {LM.TEL["empreinte"][:16]: {"ip": "127.0.0.1", "port": port, "association": True, "nom": "T"}}
    dit("mauvais code refusé", refuse(LM.associer, "AAAA-AAAA-AAAA"))
    LM.associer(code)
    t = LM._lire(LM.TELS_F, {})[LM.TEL["empreinte"][:16]]
    dit("code à usage unique", refuse(LM.associer, code))
    dit("liaison ouverte", LM.Telephone("127.0.0.1", port, t["empreinte"], t["cle"]).demander("GET", "/etat")["format"] == 1)
    dit("sans clé : refus", refuse(LM.Telephone("127.0.0.1", port, t["empreinte"], "faux").demander, "GET", "/liste"))
    dit("autre certificat : refus", refuse(LM.Telephone("127.0.0.1", port, "0" * 64, t["cle"]).demander, "GET", "/liste"))
    dit("clé du PC jamais écrite en clair sur le téléphone", t["cle"] not in LM.LIEN_F.read_text())
    LM.PC["qr"] = None
    LM.appeler = lambda *a, **k: {LM.TEL["empreinte"][:16]: {"ip": "127.0.0.1", "port": port, "association": bool(LM.TEL["code"]), "indice": LM.TEL["indice"], "nom": "T"}}
    qr = LM.donner_qr()["texte"]
    time.sleep(1.2)
    avant = len(LM._lire(LM.LIEN_F, {}))
    LM.MOBILE = True
    dit("autre QR code refusé", refuse(LM.scanner, LM.Scan(texte="https://exemple.fr")) and refuse(LM.scanner, LM.Scan(texte=LM.MARQUE_QR + "AAAA")))
    LM.scanner(LM.Scan(texte=qr))
    LM.MOBILE = False
    fin = time.time() + 15
    while LM.PC["qr"] and time.time() < fin:
        time.sleep(0.1)
    dit("QR code scanné : relié sans rien taper", LM.PC["qr"] is None and len(LM._lire(LM.LIEN_F, {})) == avant + 1)
    t = LM._lire(LM.TELS_F, {})[LM.TEL["empreinte"][:16]]
    dit("liaison par QR ouverte", LM.Telephone("127.0.0.1", port, t["empreinte"], t["cle"]).demander("GET", "/savoir")["memoires"])
    LM.donner_code.__globals__["TEL"].update(code=LM.nouveau_code(), fin=time.time() + 60, essais=0)
    for _ in range(6):
        refuse(LM.associer, "AAAA-AAAA-AAAA")
    dit("5 essais au plus", LM.TEL["code"] is None)

# ---- APK
apk.FICHE, apk.LOCALE = T / "apk.json", T / "absente.apk"
dit("pas de fiche : rien à donner", apk.fiche() is None and refuse(apk.telecharger, T))
apk.FICHE.write_text(json.dumps({"version": "0.1", "code": 1, "sha256": e(a)}), encoding="utf-8-sig")
apk._lire = lambda *x, **k: a
dit("APK conforme gardée", apk.telecharger(T / "dl").read_bytes() == a)
apk._lire = lambda *x, **k: b
dit("APK modifiée refusée", refuse(apk.telecharger, T / "dl2") and not list((T / "dl2").glob("*") if (T / "dl2").exists() else []))
# ---- don direct par le réseau
import urllib.request as U  # noqa: E402
apk.LOCALE.write_bytes(a)
apk.FICHE.write_text(json.dumps({"version": "0.1", "code": 1, "sha256": e(a), "taille": len(a)}), encoding="utf-8")
apk._adresse_pc = lambda: "127.0.0.1"
ad = apk.donner(0)
page = U.urlopen(ad, timeout=5).read().decode()
lien_apk = ad.rsplit("/", 1)[0] + page.split('href="')[1].split('"')[0]
dit("page puis APK exacte", U.urlopen(lien_apk, timeout=5).read() == a and "0.1" in page)
time.sleep(0.2)
dit("étape suivie", apk.DON["etape"] == "recu")
base = ad.rsplit("/", 1)[0]
for x in ("/", "/signature_apk.jks", ad[len(base):] + "/../signature_cle.txt", "/mapgab/serveur.py"):
    dit(f"rien d'autre n'est donné {x[:20]}", refuse(U.urlopen, base + x))
neuve = apk.donner(int(ad.split(":")[2].split("/")[0]))
dit("fenêtre rouverte : nouvelle adresse, l'ancienne ne marche plus", neuve != ad and refuse(U.urlopen, ad) and U.urlopen(neuve, timeout=5).status == 200)
apk.fermer_don()
ad = neuve
dit("fermé avec la fenêtre", refuse(U.urlopen, ad))
apk.LOCALE.write_bytes(a + b"plus")
dit("signature pas encore finie : rien à envoyer", apk.signee_ici() is None)
apk.LOCALE.write_bytes(b)
dit("APK modifiée : pas donnée", refuse(apk.donner, 0))
apk.LOCALE.unlink()
for f in ({"version": "../x", "code": 1, "sha256": e(a)}, {"version": "1.0", "code": "1", "sha256": e(a)}, {"version": "1.0", "code": 1, "sha256": "x"}):
    dit("fiche piégée refusée", apk._valide(f) is None)
from mapgab import maj, signature as SG  # noqa: E402
k = SG.nouvelle_cle()
f = json.dumps({"version": "0.2", "code": 2, "sha256": e(a)}).encode()
maj.CLE_PUBLIQUE = SG.cle_publique(k).hex()
m = json.dumps(SG.manifeste({"mobile/apk.json": f}, k, "x")).encode()
apk._lire = lambda url, *x: m if url.endswith(maj.MANIFESTE) else f
dit("nouvelle version signée proposée", (apk.nouvelle_version(1) or {}).get("version") == "0.2" and apk.nouvelle_version(2) is None)
f = f.replace(b'"code": 2', b'"code": 9')
dit("fiche changée après signature : ignorée", apk.nouvelle_version(1) is None)
# ---- mise à jour du téléphone par lui-même
from mapgab import maj_mobile as MM  # noqa: E402
MM.DOSSIER = T / "maj_mobile"
MM.APK, MM.FICHE = MM.DOSSIER / "a.apk", MM.DOSSIER / "f.json"
os.environ["MAPGAB_MOBILE"] = json.dumps({"code": 5})
dit("version plus ancienne ou égale : refusée", MM.recevoir(a, "0.5", 5, e(a)) is False and MM.attente() is None)
dit("version abîmée : refusée", refuse(MM.recevoir, a, "0.6", 6, e(b)) and MM.attente() is None)
dit("version plus récente : en attente", MM.recevoir(a, "0.6", 6, e(a)) and MM.attente()["version"] == "0.6")
os.environ["MAPGAB_MOBILE"] = json.dumps({"code": 6})
dit("une fois installée : ménage fait", MM.attente() is None and not MM.APK.exists())
os.environ.pop("MAPGAB_MOBILE")
from mapgab.francais import pour_telephone  # noqa: E402
dit("textes du PC inchangés", pour_telephone("avec WinOLS / ECM") == "avec WinOLS / ECM")
from mapgab import progression as PG  # noqa: E402
from mapgab import serveur as SV  # noqa: E402
fond = PG.Tache("Bibliothèque : apprentissage")
dit("le rangement de la bibliothèque ne retarde pas la mise à jour", MM.travail_en_cours() == "")
vrai_travail = PG.Tache("Ouverture de q2")
dit("une carto en cours d'ouverture, si", MM.travail_en_cours() == "Ouverture de q2")
fond.fin()
vrai_travail.fin()
garde_s = {k: getattr(SV.S, k, None) for k in ("journal", "travail")}
SV.S.journal, SV.S.travail = [{"x": 1}], bytearray(b"modifie")
SV.S.sha_enregistre = ""
dit("carto modifiée non enregistrée : signalée avant la mise à jour", MM._modifs())
SV.S.sha_enregistre = hashlib.sha256(b"modifie").hexdigest()
dit("carto déjà enregistrée : rien à refaire", not MM._modifs())
SV.S.travail = bytearray(b"modifiE")
dit("retouchée ensuite avec autant de modifications : signalée", MM._modifs())
SV.S.sha_enregistre = ""
for k, v in garde_s.items():
    setattr(SV.S, k, v)
# ---- emplacement de la carto : vidé sans rien perdre
import tempfile as _tf  # noqa: E402
from mapgab import surete as SU  # noqa: E402
with _tf.TemporaryDirectory() as d_:
    vieux_secours, vieux_session = SV.SECOURS, SV.SESSION_F
    SV.SECOURS, SV.SESSION_F = SU.Brouillon(SV.S, Path(d_) / "b"), Path(d_) / "session.json"
    SV.SECOURS.demarrer()
    dit("vider sans carto : sans effet", SV.fermer()["ok"])
    SV.S.nom, SV.S.base, SV.S.travail, SV.S.journal, SV.S.n_enregistre = "essai", b"abcd", bytearray(b"abXd"), [{"x": 1}], 0
    r_ = SV.fermer()
    dit("vider : plus aucune carto", r_["gardees"] and SV.S.nom is None and SV.S.base is None and SV.S.journal == [])
    dit("vider : les modifications non enregistrées restent à reprendre", (SV.SECOURS.attente() or {}).get("nom") == "essai")
    SV.S.nom, SV.S.base, SV.S.travail, SV.S.journal = "autre", b"abcd", bytearray(b"abYd"), [{"x": 2}]
    try:
        SV.fermer()
        refus = False
    except SV.HTTPException:
        refus = True
    dit("vider n'écrase jamais une reprise en attente", refus and SV.S.nom == "autre" and SV.SECOURS.attente()["nom"] == "essai")
    dit("ouverture du téléphone : même prudence, sans erreur", SV.fermer(ouverture=True)["ok"] is False and SV.S.nom == "autre")
    SV.S.journal = []
    dit("carto non modifiée : vidée à l'ouverture", SV.fermer(ouverture=True)["ok"] and SV.S.nom is None)
    SV.SECOURS, SV.SESSION_F = vieux_secours, vieux_session
# ---- code du téléphone : signé, complet, réversible
from mapgab import code_mobile as CM  # noqa: E402
import importlib.util  # noqa: E402
import io  # noqa: E402
import zipfile  # noqa: E402
R = T / "tel"
CM.RACINE, CM.ATTENTE, CM.PRET, CM.VERSION = R, R / "maj_code", R / "maj_code" / "pret.json", R / "code_mobile.json"
CM.AVIS = R / "maj_code" / "attente.json"
(R / "mapgab").mkdir(parents=True)
(R / "mapgab/a.py").write_bytes(b"x = 1\n")
(R / "mapgab/b.py").write_bytes(b"y = 1\n")
CM.VERSION.write_text('{"date": "2026-12-31T10:00:00"}')
os.environ["MAPGAB_MOBILE"] = json.dumps({"code": 8})
k = SG.nouvelle_cle()
maj.CLE_PUBLIQUE = SG.cle_publique(k).hex()


def paquet(f, date="2026-12-31T12:00:00", cle=None, **autres):
    m, b = SG.manifeste(f, cle or k, date), io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for r, o in {**f, **autres.get("faux", {})}.items():
            z.writestr(r, o)
    return m, b.getvalue()


F = {"mapgab/a.py": b"x = 2\n", "mapgab/b.py": b"y = 1\n", "mapgab/c.py": b"z = 3\n", "savoir/tests/t.py": b"", "signature_cle.txt": b"?"}
m, z = paquet(F)
dit("seulement les fichiers changés", CM.controler(m) == ["mapgab/a.py", "mapgab/c.py"])
dit("signature d'un autre : refusée", refuse(CM.controler, paquet(F, cle=SG.nouvelle_cle())[0]))
dit("version plus ancienne : ignorée", CM.controler(paquet(F, "2026-12-31T09:00:00")[0]) == [])
dit("fichier changé après signature : refusé", refuse(CM.recevoir, m, paquet(F, faux={"mapgab/a.py": b"x = 666\n"})[1]) and not CM.en_attente())
dit("code abîmé : refusé", refuse(CM.recevoir, *paquet({"mapgab/a.py": b"def ("})) and not CM.en_attente())
dit("attend la nouvelle appli", refuse(CM.recevoir, *paquet({"mapgab/a.py": b"x = 2\n", CM.MINI: b'{"apk": 9}'})) and not CM.en_attente())
for x in ("mapgab/../signature_cle.txt", "fichiers/a.bin", "mapgab\\a.py", "bibliotheque/x.json", "C:/a.py"):
    dit("jamais ailleurs que dans le code : " + x, not CM.concerne(x))
dit("version bonne : en attente, rien de posé", CM.recevoir(m, z) == 2 and (R / "mapgab/a.py").read_bytes() == b"x = 1\n")
f_dem = RACINE / "mobile" / "app" / "src" / "main" / "python" / "demarrage.py"
if f_dem.exists():
    sp = importlib.util.spec_from_file_location("demarrage", f_dem)
    D = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(D)
    D._poser_code(R)
    dit("sans accord : rien n'est posé, même en rouvrant", (R / "mapgab/a.py").read_bytes() == b"x = 1\n" and CM.en_attente() == 2)
    dit("déjà reçue : pas renvoyée", CM.controler(m) == [])
    CM.approuver()
    D._poser_code(R)
    dit("posée après accord", (R / "mapgab/a.py").read_bytes() == b"x = 2\n" and (R / "mapgab/c.py").exists() and not CM.en_attente() and (R / "maj_code_essai.json").exists())
    D._poser_code(R)
    dit("le nouveau code ne démarre pas : l'ancien revient", (R / "mapgab/a.py").read_bytes() == b"x = 1\n" and not (R / "mapgab/c.py").exists())
    dit("et cette version n'est pas reprise", CM.controler(m) == [])
    dit("une plus récente, oui", CM.controler(paquet(F, "2026-12-31T13:00:00")[0]) == ["mapgab/a.py", "mapgab/c.py"])
# base partagée : comme sur PC, signée, posée sans redémarrer
D2 = {"communaute/formes/formes_reperes.json": b'{"formes": []}', "communaute/packs/EDC16/1.xdf": b"<XDF/>", "mapgab/z.py": b"1", "communaute/x.py": b"1"}
m2 = paquet(D2, "2026-12-31T14:00:00")[0]
dit("base partagée reçue, et rien d'autre", CM.savoir_commun(m2, D2.__getitem__, lambda *a: None) == 2 and (R / "communaute/packs/EDC16/1.xdf").exists()
    and not (R / "mapgab/z.py").exists() and not (R / "communaute/x.py").exists())
dit("déjà à jour : rien de repris", CM.savoir_commun(m2, D2.__getitem__, lambda *a: None) == 0)
m3 = paquet({"communaute/formes/formes_reperes.json": b"nouveau"}, "2026-12-31T15:00:00")[0]
dit("base abîmée en route : refusée, l'ancienne reste", CM.savoir_commun(m3, lambda r: b"autre", lambda *a: None) == 0
    and (R / "communaute/formes/formes_reperes.json").read_bytes() == b'{"formes": []}')
dit("base signée par un autre : refusée", refuse(CM.savoir_commun, paquet(D2, cle=SG.nouvelle_cle())[0], D2.__getitem__))
for x in ("communaute/../signature_cle.txt", "communaute/a.py", "communaute\\a.json", "bibliotheque/x.json"):
    dit("base partagée, jamais ailleurs : " + x, not CM._de_la_communaute(x))
os.environ.pop("MAPGAB_MOBILE")
from mapgab import photos as PH  # noqa: E402
dit("photos reconnues", all(PH.est_photo(x) for x in ("a.jpg", "Screenshot.PNG", "v.mp4")) and PH.est_photo("sans_nom", b"\x89PNG\r\n\x1a\n1234")
    and PH.est_photo("x", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"))
dit("cartos jamais prises pour des photos", not any(PH.est_photo(x, b"\xff" * 16) for x in ("q2", "a.bin", "b.MOD", "530-830.OR1", "x.std", "y.ori")))
dit("photo jamais échangée", refuse(LM.chemin_sur, "fichiers/origine/Screenshot.jpg"))
PH.RACINE = T
(T / "fichiers/origine").mkdir(parents=True, exist_ok=True)
(T / "fichiers/origine/s.jpg").write_bytes(b"x")
(T / "fichiers/origine/bonne").write_bytes(b"\xff" * 64)
dit("photo mise de côté, pas effacée", PH.ecarter(T / "fichiers", lambda t: None) == ["s.jpg"] and (T / "sauvegardes/photos_ecartees/s.jpg").exists()
    and (T / "fichiers/origine/bonne").exists())
import mapgab  # noqa: E402
mapgab.MOBILE = True
for t in ("corrige le checksum (WinOLS / ECM Titanium) avant écriture", "à confirmer avec WinOLS / ECM avant d'écrire.",
          "charge un A2L/DAMOS ou passe par ECM/WinOLS)", "passe le fichier dans WinOLS (module checksum) ou ECM Titanium avant écriture"):
    dit("texte du téléphone sans WinOLS ni ECM : " + pour_telephone(t), not any(m in pour_telephone(t) for m in ("WinOLS", "ECM")))
mapgab.MOBILE = False
print(f"{ok}/{n} réussis")
sys.exit(ok != n)
