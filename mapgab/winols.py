"""Comparaison avec les « cartes potentielles » de WinOLS (version gratuite incluse).

Lecture de la liste affichée dans WinOLS par l'automatisation Windows (lecture seule : aucun clic, aucune saisie).
WinOLS tourne souvent en administrateur : MapGab doit alors être lancé en administrateur aussi (lancer_admin.bat).
La liste peut aussi être collée à la main (adresse + type par ligne)."""
import json
import re
from pathlib import Path
import numpy as np

DOSSIER = Path(__file__).resolve().parent.parent / "bibliotheque" / "winols"
LIGNE = re.compile(r"\b([0-9A-Fa-f]{5,8})\b\s+(?:Carte\s+)?[\"«]?([^\"»\n]*?(?:Bosch|Statistiques|Map|Carte)[^\"»\n]*)[\"»]?", re.I)


def analyser_texte(texte):
    """Extrait (adresse, type) de lignes du style « 1C1674 Carte "Bosch II 16" »."""
    out = []
    for l in texte.splitlines():
        m = LIGNE.search(l)
        if m:
            out.append({"adresse": int(m.group(1), 16), "type": m.group(2).strip()})
    return out


DERNIER_ATTENDU = {"n": None}


def sauver(sw, liste, attendu=None):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    attendu = attendu if attendu is not None else DERNIER_ATTENDU["n"]
    (DOSSIER / f"{sw or 'inconnu'}.json").write_text(json.dumps({"attendu": attendu, "cartes": liste}), encoding="utf-8")


def noter_vide(sw):
    """WinOLS a ouvert ce fichier et n'y propose aucune carte : noté, pour ne pas le relancer à chaque ouverture."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    (DOSSIER / f"{sw or 'inconnu'}.json").write_text(json.dumps({"attendu": 0, "cartes": [], "vide": True}), encoding="utf-8")


def vide(sw):
    try:
        return bool(json.loads((DOSSIER / f"{sw or 'inconnu'}.json").read_text(encoding="utf-8")).get("vide"))
    except Exception:  # noqa
        return False


def charger(sw, meme_incomplete=False):
    """Liste WinOLS gardée. Une liste incomplète (lecture d'écran interrompue) n'est pas réutilisée :
    WinOLS sera relancé pour la relire en entier."""
    f = DOSSIER / f"{sw or 'inconnu'}.json"
    if not f.exists():
        return []
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):               # fichier abîmé : WinOLS sera simplement relancé
        return []
    if isinstance(d, list):                     # ancien format : sans le nombre attendu
        return d if (len(d) >= 60 or meme_incomplete) else []
    if d.get("attendu") and len(d["cartes"]) < 0.9 * d["attendu"] and not meme_incomplete:
        return []
    return d["cartes"]


def lire_fenetre(log=print, dernier_projet=False):
    """Lit la liste « Cartes potentielles » de la fenêtre WinOLS ouverte. Renvoie (liste, diagnostic)."""
    try:
        from pywinauto import Desktop
    except ImportError:
        return [], "Module pywinauto absent (relance MapGab : il s'installe au démarrage)"
    diag = []
    for backend in ("uia", "win32"):
        try:
            fen = [w for w in Desktop(backend=backend).windows() if "WinOLS" in (w.window_text() or "")]
        except Exception as e:  # noqa
            diag.append(f"{backend} : {e}")
            continue
        if not fen:
            diag.append(f"{backend} : aucune fenêtre WinOLS trouvée (ou WinOLS en administrateur et MapGab non)")
            continue
        textes, classes = [], {}
        principale = sorted(fen, key=lambda w: -len(w.window_text() or ""))[0] if backend == "win32" else fen[0]
        try:
            for el in principale.descendants():
                try:
                    classes[el.class_name()] = classes.get(el.class_name(), 0) + 1
                except Exception:  # noqa
                    pass
                try:
                    t = el.window_text()
                except Exception:  # noqa
                    continue
                if t:
                    textes.append(t)
                if backend == "win32" and el.class_name() in ("SysTreeView32", "SysListView32"):
                    try:
                        if el.class_name() == "SysTreeView32":
                            def parcours(it):
                                for ch in it.children():
                                    textes.append(ch.text()); parcours(ch)
                            for r in el.roots():
                                textes.append(r.text()); parcours(r)
                        else:
                            for i in range(el.item_count()):
                                textes.append(" ".join(el.item(i, j).text() for j in range(el.column_count() or 1)))
                    except Exception as e:  # noqa
                        diag.append(f"liste {el.class_name()} illisible : {e}")
        except Exception as e:  # noqa
            diag.append(f"{backend} : parcours impossible ({e})")
            continue
        if dernier_projet:
            idx = [i for i, t in enumerate(textes) if ".ols" in t]
            if idx:
                textes = textes[idx[-1]:]
        liste = analyser_texte("\n".join(textes))
        top = ", ".join(f"{k}×{v}" for k, v in sorted(classes.items(), key=lambda kv: -kv[1])[:8])
        diag.append(f"{backend} : {len(textes)} textes lus, {len(liste)} cartes reconnues (contrôles : {top})")
        if liste:
            return liste, " ; ".join(diag)
    return [], " ; ".join(diag)


def comparer(cartes, liste, data, reco=None):
    """Superpose la liste WinOLS (adresses = début des valeurs) et les cartes MapGab, avec un avis par carte."""
    reco = reco or {}
    par_donnees = {c.data_offset: c for c in cartes}
    zones = sorted((min(c.offset, c.data_offset), c.fin, c) for c in cartes)
    w_adr = {x["adresse"] for x in liste}
    lignes = []
    for x in liste:
        a, t = x["adresse"], x["type"]
        c = par_donnees.get(a)
        if c:
            r = reco.get(c.offset, {})
            lignes.append({"adresse": a, "carte": c.offset, "winols": t, "mapgab": c.nom, "taille": f"{c.nx}×{c.ny}", "etat": "commune",
                           "role": r.get("role", ""), "avis": "Trouvée par les deux : emplacement confirmé."})
            continue
        dans = next((z[2] for z in zones if z[0] <= a < z[1]), None)
        if dans:
            avis = (f"WinOLS la place dans la zone de {dans.nom} ({dans.nx}×{dans.ny}) : les deux logiciels lisent "
                    f"les mêmes octets différemment. ")
            if "Statistiques" in t:
                avis += "Le type « Statistiques » de WinOLS désigne souvent des compteurs ou tables d'adaptation : la lecture MapGab (carte) est à vérifier."
            elif "III" in t or "IV" in t:
                avis += "Les types Bosch III / IV ont des axes séparés ou des compteurs 8 bits : la lecture WinOLS est probablement la bonne."
            else:
                avis += "Vérifie la forme dans les deux logiciels."
            lignes.append({"adresse": a, "carte": dans.offset, "winols": t, "mapgab": dans.nom, "taille": f"{dans.nx}×{dans.ny}", "etat": "désaccord",
                           "role": "", "avis": avis})
            continue
        lignes.append({"adresse": a, "winols": t, "mapgab": "", "taille": "", "etat": "WinOLS seul", "role": "",
                       "avis": _avis_inconnue(a, t, data)})
    for c in cartes:
        if c.ny > 1 and c.data_offset not in w_adr and not any(c.data_offset <= x["adresse"] < c.fin for x in liste):
            r = reco.get(c.offset, {})
            lignes.append({"adresse": c.data_offset, "carte": c.offset, "winols": "", "mapgab": c.nom, "taille": f"{c.nx}×{c.ny}",
                           "etat": "MapGab seul", "role": r.get("role", ""),
                           "avis": ("Rôle reconnu par MapGab (" + r["role"] + ") : carte réelle que WinOLS ne propose pas."
                                    if r.get("role") else _avis_mapgab(c, data))})
    lignes.sort(key=lambda l: l["adresse"])
    resume = {k: sum(1 for l in lignes if l["etat"] == k) for k in ("commune", "désaccord", "WinOLS seul", "MapGab seul")}
    return {"lignes": lignes, "resume": resume}


def _avis_inconnue(a, t, data):
    if a + 64 > len(data):
        return "Adresse hors du fichier."
    w = np.frombuffer(data[a:a + 64], ">u2")
    w2 = np.frombuffer(data[a:a + 64], "<u2")
    lisse = lambda v: float(np.mean(np.abs(np.diff(v.astype(float))))) / (np.ptp(v) + 1)
    ordre = "Hi-Lo" if lisse(w) < lisse(w2) else "Lo-Hi"
    if "Statistiques" in t:
        return "Type « Statistiques » : en général des compteurs / valeurs d'adaptation, rarement utile en préparation."
    if "8" in t.split()[-1] and "16" not in t:
        return "Carte 8 bits : MapGab ne cherche que des cartes 16 bits ; à examiner dans WinOLS (souvent seuils ou corrections)."
    if "III" in t or "IV" in t:
        return f"Carte à axes séparés ou compteurs 8 bits (non détectée par MapGab). Utilise l'identification par log ou le transfert de définition pour la nommer."
    return f"Carte que MapGab n'a pas détectée (probablement en-tête atypique). À nommer par log ou par transfert."


def _avis_mapgab(c, data):
    v = c.lire(data).astype(float)
    if np.ptp(v) == 0:
        return "Valeurs toutes identiques : probablement une fausse détection MapGab (zone vide ou tableau constant)."
    var = np.mean(np.abs(np.diff(v, axis=1))) + (np.mean(np.abs(np.diff(v, axis=0))) if c.ny > 1 else 0)
    if var / (np.ptp(v) + 1) > 0.35:
        return "Valeurs très irrégulières : probablement une fausse détection MapGab."
    return "Carte régulière avec axes valides, non proposée par WinOLS : probablement réelle (WinOLS ne liste pas tout). À nommer par log ou transfert."


# ======================================================================
# Pilotage complet de WinOLS (version gratuite) pour un fichier inconnu
# ======================================================================
EXE_DEFAUT = r"C:\Program Files\EVC\WinOLS_Demo\ols.64bit.exe"


class EtapeRatee(Exception):
    pass


def est_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa
        return False


def piloter(chemin_fichier, exe=EXE_DEFAUT, log=print):
    """Ouvre le fichier dans WinOLS, laisse WinOLS trouver ses cartes (mode constructeur reconnu),
    puis lit la liste. Aucun enregistrement, aucun export. Renvoie la liste [{adresse, type}]."""
    import time
    from pathlib import Path as _P
    try:
        from pywinauto import Application
    except ImportError:
        raise EtapeRatee("module pywinauto absent (relance MapGab pour l'installer)")
    if not _P(exe).exists():
        raise EtapeRatee(f"WinOLS introuvable : {exe} (indique son chemin dans l'onglet Bibliothèque)")
    if not est_admin():
        raise EtapeRatee("WinOLS tourne en administrateur : lance MapGab avec lancer_admin.bat pour pouvoir le piloter")

    def attendre(cond, delai, quoi):
        fin = time.time() + delai
        while time.time() < fin:
            r = cond()
            if r:
                return r
            time.sleep(0.4)
        raise EtapeRatee(f"délai dépassé : {quoi}")

    def fenetre(app, motif):
        for w in app.windows():
            try:
                if re.search(motif, w.window_text() or "") and w.is_visible():
                    return w
            except Exception:  # noqa
                continue
        return None

    def cliquer(w, motif):
        for b in w.descendants():
            try:
                if re.fullmatch(motif, (b.window_text() or "").replace("&", "").strip()):
                    b.click_input(); return True
            except Exception:  # noqa
                continue
        return False

    def valider_messages(app, mots=("obsolète", "obsolete", "recherche automatique", "cartes", "carte")):
        n = 0
        for w in app.windows():
            try:
                if not w.is_visible() or w.class_name() != "#32770":   # boîtes de message Windows
                    continue
                texte = " ".join((c.window_text() or "") for c in w.descendants())
                if any(m in texte.lower() for m in mots):
                    if cliquer(w, "OK"):
                        n += 1
            except Exception:  # noqa
                continue
        return n

    app = Application(backend="win32")
    lance_ici = False
    try:
        app.connect(path=exe, timeout=2)
        log("WinOLS déjà ouvert : connexion")
    except Exception:  # noqa
        log("Lancement de WinOLS (ne touche pas à la souris ni au clavier pendant l'analyse)…")
        app.start(f'"{exe}"')
        lance_ici = True
        time.sleep(6)
    try:
        return _piloter(app, chemin_fichier, log, attendre, fenetre, cliquer, valider_messages)
    finally:
        if lance_ici:                       # WinOLS ouvert par MapGab : refermé sans rien enregistrer
            try:
                app.kill()
                log("WinOLS refermé (rien n'est enregistré)")
            except Exception:  # noqa
                pass


def _piloter(app, chemin_fichier, log, attendre, fenetre, cliquer, valider_messages):
    import time
    DERNIER_ATTENDU["n"] = None
    for _ in range(10):                      # message « version obsolète »
        if not valider_messages(app):
            break
        time.sleep(1.5)
    principale = attendre(lambda: fenetre(app, r"^WinOLS5? ?Demo|^WinOLS5"), 40, "fenêtre principale de WinOLS")
    try:
        principale.maximize()               # la lecture à l'écran a besoin de la place
    except Exception:  # noqa
        pass
    from pywinauto import keyboard

    def touches(k):
        """Raccourci envoyé à WinOLS au premier plan. (type_keys refuse d'agir si une boîte modale est
        ouverte : on ferme d'abord les messages, puis on envoie au clavier.)"""
        valider_messages(app)
        try:
            principale.restore()
        except Exception:  # noqa
            pass
        try:
            principale.set_focus()
        except Exception:  # noqa
            pass
        time.sleep(0.4)
        keyboard.send_keys(k)

    log("WinOLS : nouveau projet + import du fichier")
    wiz = None
    for essai in range(3):
        touches("^n")
        time.sleep(2)
        touches("^i")
        try:
            wiz = attendre(lambda: fenetre(app, r"^Import-Wizard"), 20, "assistant d'import (Ctrl+I)")
            break
        except EtapeRatee:
            valider_messages(app)
            keyboard.send_keys("{ESC}")
    if wiz is None:
        raise EtapeRatee("l'assistant d'import de WinOLS ne s'ouvre pas")
    edits = [e for e in wiz.descendants(class_name="Edit") if e.is_visible()]
    if not edits:
        raise EtapeRatee("champ du nom de fichier introuvable dans l'assistant d'import")
    champ = max(edits, key=lambda e: e.rectangle().width())
    # saisie « au clavier » : WinOLS ne voit pas un texte simplement posé dans le champ
    chemin_cle = "".join("{" + ch + "}" if ch in "{}+^%~()[]" else ch for ch in str(chemin_fichier))
    try:
        champ.click_input()
    except Exception:  # noqa
        champ.set_focus()
    keyboard.send_keys("^a{BACKSPACE}")
    keyboard.send_keys(chemin_cle, with_spaces=True, pause=0.01)
    time.sleep(0.8)
    try:                                        # vérifie la saisie ; sinon on pose le texte directement
        if (champ.window_text() or "").strip().lower() != str(chemin_fichier).lower():
            champ.set_edit_text(str(chemin_fichier))
            time.sleep(0.3)
            keyboard.send_keys("{END}")
    except Exception:  # noqa
        pass
    termine = False
    for essai in range(4):
        if essai == 0 and cliquer(wiz, r"Terminer imm.*"):
            pass
        else:                                   # sinon on avance étape par étape jusqu'à la fin de l'assistant
            if not (cliquer(wiz, r"Terminer imm.*") or cliquer(wiz, r"Terminer|Suivant.*|Finish|Next.*")):
                keyboard.send_keys("{ENTER}")
        try:
            attendre(lambda: fenetre(app, r"^Import-Wizard") is None, 25, "fin de l'import")
            termine = True
            break
        except EtapeRatee:
            valider_messages(app)
    if not termine:
        try:                                    # garde une image de l'assistant pour comprendre
            from . import ocr
            w = fenetre(app, r"^Import-Wizard")
            if w:
                r_ = w.rectangle()
                ocr.lire(r_.left, r_.top, r_.right - r_.left, r_.bottom - r_.top, 2)
                ocr.garder_debug("winols_import")
        except Exception:  # noqa
            pass
        raise EtapeRatee("l'assistant d'import de WinOLS ne se termine pas (fichier refusé ?)")
    time.sleep(2)
    for _ in range(6):                       # « la recherche automatique a trouvé N cartes… »
        if valider_messages(app):
            break
        time.sleep(1)
    log("WinOLS : reconnaissance du calculateur (propriétés du projet)")
    touches("+p")
    props = attendre(lambda: fenetre(app, r"^Propri.t.s du projet"), 15, "propriétés du projet (Maj+P)")
    if cliquer(props, r"Recherche de donn.es.*"):
        time.sleep(4)
        for w in app.windows():          # fenêtre « données trouvées » : on accepte
            try:
                if w.is_visible() and w.handle != props.handle and w.class_name() == "#32770":
                    cliquer(w, "OK")
            except Exception:  # noqa
                pass
        time.sleep(1)
    else:
        log("WinOLS : bouton de recherche de données absent, on garde la recherche de base")
    cliquer(props, "OK")
    time.sleep(8)                            # nouvelle recherche de cartes avec le mode constructeur
    valider_messages(app)
    log("WinOLS : lecture de la liste des cartes potentielles")
    liste, diag = lire_fenetre(log, dernier_projet=True)
    if not liste:      # liste dessinée par WinOLS (illisible par l'automatisation) : lecture à l'écran (OCR Windows)
        log("WinOLS : liste non accessible directement, lecture à l'écran (OCR Windows)…")
        liste = lire_par_ocr(principale, log)
    if not liste:
        raise EtapeRatee("liste des cartes non lue : " + diag)
    log(f"WinOLS : {len(liste)} cartes potentielles lues")
    return liste


# ----------------------------------------------------------------------
# Lecture de la liste à l'écran : WinOLS dessine lui-même son arbre de cartes (rien de lisible par
# l'automatisation Windows). On déplie « Cartes potentielles » du dernier projet, puis on lit l'écran page
# par page avec l'OCR intégré à Windows (aucune installation).
# ----------------------------------------------------------------------
_HEX_OCR = str.maketrans({"O": "0", "o": "0", "Q": "0", "I": "1", "l": "1", "|": "1", "i": "1", "S": "5", "s": "5",
                          "Z": "2", "z": "2", "G": "6", "g": "9", "T": "7", "b": "B", "d": "D", "e": "E", "c": "C",
                          "f": "F", "a": "A"})
LIGNE_OCR = re.compile(r"^\s*(\S{4,7})\s+(Car\w*|Cou\w*|Val\w*|Map\w*|Kenn\w*)\s*[\"“”«']?\s*(.*?)[\"“”»']?\s*$", re.I)
ENTETE = re.compile(r"Cartes?\s+potentielles?\s*\((\d+)\)", re.I)


def _fusion(lignes, tol=7):
    """L'OCR de Windows rend parfois chaque mot comme une ligne (« 1D21FA », « Carte », « "Bosch 16" ») :
    on regroupe les morceaux d'une même hauteur, de gauche à droite, en une seule ligne."""
    rangs = []
    for l in sorted(lignes, key=lambda l: (l["y"], l["x"])):
        r = next((r for r in rangs if abs(r["y"] - l["y"]) <= tol), None)
        if r is None:
            rangs.append({"x": l["x"], "y": l["y"], "morceaux": [l]})
        else:
            r["morceaux"].append(l)
    out = []
    for r in rangs:
        m = sorted(r["morceaux"], key=lambda l: l["x"])
        out.append({**m[0], "x": m[0]["x"], "y": r["y"], "t": " ".join(x["t"] for x in m)})
    return out


def ocr_zone(x, y, w, h, facteur=3):
    from . import ocr
    try:
        return _fusion(ocr.lire(x, y, w, h, facteur))
    except ocr.OcrIndisponible as e:
        raise EtapeRatee(f"lecture d'écran impossible : {e}")


def _adresse_ocr(tok):
    t = tok.translate(_HEX_OCR).upper()
    return int(t, 16) if re.fullmatch(r"[0-9A-F]{4,7}", t) else None


def lire_par_ocr(principale, log=print, max_pages=80):
    import time
    from pywinauto import mouse, keyboard
    r = principale.rectangle()
    # le panneau « Sélection de la carte » est à gauche : on lit le tiers gauche de la fenêtre
    zx, zy, zw, zh = r.left, r.top + 60, int((r.right - r.left) * 0.34), (r.bottom - r.top) - 90
    principale.set_focus()
    mouse.move(coords=(r.right - 40, r.bottom - 40))          # pas d'infobulle sur la liste
    time.sleep(0.4)
    lignes = ocr_zone(zx, zy, zw, zh)
    # un clic dans l'arbre puis « Fin » : on descend au dernier nœud = dossier du projet qu'on vient de créer
    cible = next((l for l in lignes if ENTETE.search(l["t"]) or "hexdump" in l["t"].lower() or LIGNE_OCR.match(l["t"])), None)
    if cible:
        mouse.click(coords=(cible["x"] + 20, cible["y"]))
        time.sleep(0.3)
        # WinOLS rouvre les anciens projets dépliés : on replie tout (Début, puis ← ↓ sur chaque projet),
        # puis Fin = dernier projet (celui qu'on vient de créer) et → pour le déplier
        keyboard.send_keys("{HOME}")
        time.sleep(0.3)
        for _ in range(4):
            keyboard.send_keys("{LEFT}{DOWN}" * 15)
            time.sleep(0.3)
        keyboard.send_keys("{END}")
        time.sleep(0.3)
        keyboard.send_keys("{RIGHT}")
        mouse.move(coords=(r.right - 40, r.bottom - 40))
        time.sleep(0.8)
        lignes = ocr_zone(zx, zy, zw, zh)
    entetes = [(l, ENTETE.search(l["t"])) for l in lignes if ENTETE.search(l["t"])]
    for _ in range(12):                         # pas visible : on descend page par page pour le trouver
        if entetes:
            break
        keyboard.send_keys("{PGDN}")
        mouse.move(coords=(r.right - 40, r.bottom - 40))
        time.sleep(0.5)
        lignes = ocr_zone(zx, zy, zw, zh)
        entetes = [(l, ENTETE.search(l["t"])) for l in lignes if ENTETE.search(l["t"])]
    if entetes:
        l_ent, m = max(entetes, key=lambda e: e[0]["y"])     # le dernier projet est le plus bas
        attendu = int(m.group(1))
        DERNIER_ATTENDU["n"] = attendu
        log(f"WinOLS : {attendu} cartes potentielles annoncées, lecture à l'écran…")
        mouse.click(coords=(l_ent["x"] + 20, l_ent["y"]))
        time.sleep(0.3)
        keyboard.send_keys("{RIGHT}")                       # déplier
        time.sleep(0.6)
        keyboard.send_keys("{DOWN}")
        y_min = l_ent["y"]
    else:
        # en-tête hors de l'écran mais la liste des cartes est affichée : on la lit telle quelle, du haut
        lignes = ocr_zone(zx, zy, zw, zh)
        if not any(LIGNE_OCR.match(l["t"]) for l in lignes):
            raise EtapeRatee("dossier « Cartes potentielles » introuvable à l'écran (agrandis la fenêtre WinOLS)")
        attendu, y_min = 10 ** 6, -1
        DERNIER_ATTENDU["n"] = None
        log("WinOLS : liste des cartes affichée (en-tête hors écran), lecture à l'écran…")
        c0 = next(l for l in lignes if LIGNE_OCR.match(l["t"]))
        mouse.click(coords=(c0["x"] + 20, c0["y"]))
        time.sleep(0.3)
        keyboard.send_keys("{HOME}")
    trouvees, vides = {}, 0
    for page in range(max_pages):
        mouse.move(coords=(r.right - 40, r.bottom - 40))
        time.sleep(0.35)
        nouvelles = 0
        for l in ocr_zone(zx, zy, zw, zh):
            if page == 0 and l["y"] <= y_min:                 # au 1er écran : seulement sous l'en-tête du projet
                continue
            mm = LIGNE_OCR.match(l["t"])
            if not mm:
                continue
            a = _adresse_ocr(mm.group(1))
            if a is None or a in trouvees:
                continue
            trouvees[a] = {"adresse": a, "type": mm.group(3).strip().strip('"') or mm.group(2)}
            nouvelles += 1
        if len(trouvees) >= attendu:
            break
        vides = vides + 1 if nouvelles == 0 else 0
        if vides >= 3:
            break
        if vides == 0:
            keyboard.send_keys("{PGDN}")
        else:                                   # la liste n'a pas bougé : molette au-dessus de la liste
            mouse.click(coords=(zx + zw // 3, zy + zh // 2))
            mouse.scroll(coords=(zx + zw // 3, zy + zh // 2), wheel_dist=-12)
            keyboard.send_keys("{PGDN}")
        time.sleep(0.5)
        if page % 3 == 0:
            log(f"WinOLS : {len(trouvees)} cartes lues à l'écran")
    liste = sorted(trouvees.values(), key=lambda d: d["adresse"])
    log(f"WinOLS : {len(liste)}" + (f"/{attendu}" if attendu < 10 ** 6 else "") + " cartes lues à l'écran (OCR)")
    return liste


def corriger_adresses(liste, offsets):
    """L'OCR peut confondre 8/B, 0/D, 5/S… : une adresse absente des cartes MapGab est corrigée si une
    seule variante proche correspond à une carte détectée."""
    offs, paires = set(offsets), {"8": "B", "B": "8", "0": "D", "D": "0", "6": "B", "E": "F", "F": "E", "1": "7", "7": "1"}
    n = 0
    for d in liste:
        a = d["adresse"]
        if a in offs:
            continue
        h = f"{a:X}"
        cands = set()
        for i, ch in enumerate(h):
            if ch in paires:
                cands.add(int(h[:i] + paires[ch] + h[i + 1:], 16))
        bons = [c for c in cands if c in offs]
        if len(bons) == 1:
            d["adresse"], d["corrigee"] = bons[0], True
            n += 1
    return n
