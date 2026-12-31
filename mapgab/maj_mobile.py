"""MapGab mobile se met à jour tout seul, comme MapGab PC.

La nouvelle version arrive de deux façons : du PC associé (par le lien chiffré, sans Internet) ou de GitHub à l'ouverture, si elle
figure dans la liste signée par le poste source. Dans les deux cas Android refuse toute appli qui n'est pas signée par la même
clé que celle déjà installée. Rien ne s'installe tout seul : MapGab prévient, et l'utilisateur choisit le moment. Si une carto est
modifiée, elle est d'abord enregistrée."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "maj_mobile"
APK, FICHE = DOSSIER / "MapGab-Mobile.apk", DOSSIER / "fiche.json"
# travaux de fond : ils reprennent tout seuls après un redémarrage, ils ne le retardent pas (même règle que sur le PC)
DE_FOND = ("Bibliothèque", "Assistant IA", "Empreintes", "Scan unique", "Savoir partagé", "Style des pros", "Banc de test")
ETAT = {"version": None, "etape": "", "erreur": "", "plus_tard": None, "garde": None}
_verrou = threading.Lock()


def _code():
    from .lien_mobile import _infos
    return int(_infos().get("code") or 0)


def droits():
    """Ce que le téléphone autorise à MapGab : notifications, et se rouvrir seul après une mise à jour."""
    try:
        from java import jclass
        return json.loads(str(jclass("fr.mapgab.mobile.Maj").droits()))
    except Exception:  # noqa — essais hors d'un téléphone
        return {}


def attente():
    """Fiche de la version reçue et pas encore installée, sinon None. Une version déjà installée est effacée."""
    try:
        f = json.loads(FICHE.read_text(encoding="utf-8"))
        if int(f["code"]) > _code() and APK.stat().st_size == f["taille"]:
            return f
        for p in (APK, FICHE):
            p.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def recevoir(octets, version, code, sha256):
    """Range une nouvelle version après contrôle de son empreinte. L'installation se fera au premier moment libre."""
    if int(code) <= _code():
        return False
    if hashlib.sha256(octets).hexdigest() != sha256:
        raise ValueError("mise à jour abîmée pendant l'envoi")
    with _verrou:
        DOSSIER.mkdir(parents=True, exist_ok=True)
        FICHE.unlink(missing_ok=True)
        t = APK.with_suffix(".tmp")
        t.write_bytes(octets)
        os.replace(t, APK)
        FICHE.write_text(json.dumps({"version": str(version)[:20], "code": int(code), "sha256": sha256, "taille": len(octets)}), encoding="utf-8")
        ETAT.update(version=str(version)[:20], etape="recue", erreur="")
    return True


def _modifs():
    """Vrai si la carto ouverte contient un travail absent du dernier fichier enregistré (comparé octet par octet, pas au nombre)."""
    from .serveur import S
    return bool(S.journal) and hashlib.sha256(bytes(S.travail)).hexdigest() != getattr(S, "sha_enregistre", "")


def travail_en_cours():
    """Nom du travail qui ne doit pas être coupé (ouverture, calcul, analyse…), "" sinon."""
    from . import progression as PG
    t = [t for t in PG.liste() if not t["fini"] and not str(t["nom"]).startswith(DE_FOND)]
    return t[0]["nom"] if t else ""


def avis():
    """Pour l'écran : la mise à jour prête et ce qu'il faut faire avant de la lancer. None s'il n'y en a pas."""
    from . import code_mobile
    from .serveur import DIAG
    f = attente()
    if f:
        i, genre, v = f["sha256"][:12], "appli", f["version"]
    elif code_mobile.en_attente():
        d = code_mobile.date_recue()
        i, genre, v = d, "code", f"{d[8:10]}/{d[5:7]} à {d[11:16]}"
    else:
        return None
    return {"id": i, "genre": genre, "version": v, "modifs": _modifs(), "log": bool(DIAG.fichier), "voiture": DIAG.session is not None,
            "travail": travail_en_cours(), "plus_tard": ETAT.get("plus_tard") == i}


def plus_tard():
    a = avis()
    ETAT["plus_tard"] = a["id"] if a else None           # reproposée à la prochaine ouverture, ou par le bouton « PC »


def lancer(log):
    """L'utilisateur a dit oui. Le travail est d'abord mis à l'abri : log arrêté proprement, carto modifiée enregistrée."""
    from . import code_mobile
    from .serveur import DIAG, enregistrer
    a = avis()
    if not a:
        raise ValueError("Aucune mise à jour en attente")
    if a["travail"]:
        raise ValueError(f"Attends la fin de « {a['travail']} », puis relance la mise à jour")
    if DIAG.fichier:
        DIAG.arreter_log()
    garde = enregistrer(None)["fichier"] if a["modifs"] else None
    if DIAG.session is not None:
        DIAG.deconnecter()

    def suite():
        try:
            time.sleep(2.5)                              # le temps de lire l'écran
            if a["genre"] == "appli":
                _installer(attente(), log)
                ETAT.update(etape="")
                return
            from java import jclass
            code_mobile.approuver()
            jclass("fr.mapgab.mobile.Maj").relancer()
            time.sleep(20)
            ETAT.update(etape="", erreur="Ferme MapGab et rouvre-le pour finir la mise à jour")
        except Exception as e:  # noqa
            ETAT.update(etape="", erreur=str(e))
            log(f"Mise à jour de MapGab mobile impossible : {e}", "attention")
    ETAT.update(garde=garde, version=a["version"], etape="installation" if a["genre"] == "appli" else "redemarrage", erreur="")
    log("Mise à jour de MapGab mobile lancée" + (f" ; travail enregistré : {garde}" if garde else ""), "ok")
    threading.Thread(target=suite, daemon=True).start()
    return garde


def _ecran_android(f):
    """Ouvre l'écran d'installation d'Android : il reste affiché pendant que MapGab est remplacé, et finit par un bouton « Ouvrir ».
    L'installation silencieuse fermait MapGab sans rien dire : des téléphones bloquent toute notification d'une appli remplacée."""
    from java import jclass
    c = jclass("fr.mapgab.mobile.App").contexte()
    if jclass("android.os.Build$VERSION").SDK_INT < 29:
        return False
    r, V = c.getContentResolver(), jclass("android.content.ContentValues")()
    V.put("_display_name", f"MapGab-Mobile-{f['version']}.apk")
    V.put("mime_type", "application/vnd.android.package-archive")
    uri = r.insert(jclass("android.provider.MediaStore$Downloads").EXTERNAL_CONTENT_URI, V)
    s = r.openOutputStream(uri)
    try:
        with open(APK, "rb") as a:
            while b := a.read(1 << 20):
                s.write(b)
    finally:
        s.close()
    (DOSSIER / "a_effacer.txt").write_text(str(uri.toString()), encoding="utf-8")
    I = jclass("android.content.Intent")
    c.startActivity(I(I.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                    .addFlags(I.FLAG_GRANT_READ_URI_PERMISSION | I.FLAG_ACTIVITY_NEW_TASK))
    return True


def _menage():
    """La copie donnée à l'installateur d'Android est retirée de Téléchargements à l'ouverture suivante."""
    p = DOSSIER / "a_effacer.txt"
    if p.exists():
        try:
            from java import jclass
            jclass("fr.mapgab.mobile.App").contexte().getContentResolver().delete(jclass("android.net.Uri").parse(p.read_text(encoding="utf-8")), None, None)
        except Exception as e:  # noqa — déjà effacée
            print("ménage :", e)
        p.unlink(missing_ok=True)


def _installer(f, log):
    from java import jclass
    if hashlib.sha256(APK.read_bytes()).hexdigest() != f["sha256"]:
        FICHE.unlink(missing_ok=True)
        raise ValueError("fichier de mise à jour modifié : effacé")
    ETAT.update(version=f["version"], etape="installation")
    log(f"MapGab mobile {f['version']} est prêt : touche « Mettre à jour », puis « Ouvrir »", "ok")
    try:
        if _ecran_android(f):
            return
    except Exception as e:  # noqa — téléphone sans cet écran : installation silencieuse
        print("écran d'installation :", type(e).__name__, e)
    jclass("fr.mapgab.mobile.Maj").installer(str(APK))


def _internet(log):
    from . import apk
    try:
        n = apk.nouvelle_version(_code())
        a = attente()
        if not n or (a and a["code"] >= n["code"]):
            return
        log(f"MapGab mobile {n['version']} est disponible : téléchargement…", "info")
        recevoir(apk._lire(n["url"], apk.TAILLE_MAX, 120), n["version"], n["code"], n["sha256"])
    except Exception as e:  # noqa — hors ligne ou pas encore publiée : au prochain démarrage
        print("mise à jour mobile :", type(e).__name__, e)


def veiller(log):
    """Une vérification sur Internet à l'ouverture. Ensuite, l'écran prévient ; c'est l'utilisateur qui lance."""
    def travail():
        time.sleep(8)
        _menage()
        from . import code_mobile
        code_mobile.veiller(log)
        _internet(log)
    threading.Thread(target=travail, daemon=True).start()
