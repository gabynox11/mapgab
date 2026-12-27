"""Base de codes défaut multimarque : génériques (toutes marques) + constructeur (P1xxx, selon la marque).
Règle : on n'invente jamais. Un code constructeur sans définition fiable est annoncé comme tel, avec ce que sa structure permet de dire."""
import json
import re
import unicodedata
from pathlib import Path

DONNEES = Path(__file__).resolve().parent / "donnees"
CODE = re.compile(r"^([PCBU][0-3][0-9A-F]{3})(?:[-: ]?([0-9A-F]{2}))?$")
# groupes qui partagent leurs codes constructeur : clé -> (nom affiché, marques telles que lues dans le numéro de châssis ou dites)
GROUPES = {
    "FIAT": ("Alfa Romeo / Fiat / Lancia", "alfa romeo fiat lancia abarth"),
    "VAG": ("Volkswagen / Audi / Seat / Skoda", "volkswagen vw audi seat skoda cupra porsche"),
    "PSA": ("Peugeot / Citroën / DS", "peugeot citroen ds"), "RENAULT": ("Renault / Dacia", "renault dacia"),
    "BMW": ("BMW / Mini", "bmw mini"), "MERCEDES": ("Mercedes / Smart", "mercedes benz mercedes-benz smart"),
    "OPEL": ("Opel", "opel vauxhall"), "FORD": ("Ford", "ford"), "VOLVO": ("Volvo", "volvo"), "TOYOTA": ("Toyota / Lexus", "toyota lexus"),
    "NISSAN": ("Nissan / Infiniti", "nissan infiniti"), "HONDA": ("Honda", "honda acura"), "MAZDA": ("Mazda", "mazda"),
    "KIA": ("Kia / Hyundai", "kia hyundai"), "MITSUBISHI": ("Mitsubishi", "mitsubishi"), "SUBARU": ("Subaru", "subaru"),
    "SUZUKI": ("Suzuki", "suzuki"), "JAGUAR": ("Jaguar / Land Rover", "jaguar land rover land-rover"), "CHRYSLER": ("Chrysler / Jeep / Dodge", "chrysler jeep dodge"),
}
OUTIL = {"FIAT": "MultiECUScan ou AlfaOBD", "VAG": "VCDS ou ODIS", "PSA": "Diagbox", "RENAULT": "Clip ou DDT4All", "BMW": "ISTA", "MERCEDES": "Xentry",
         "OPEL": "OP-COM ou GDS2", "FORD": "FORScan", "MAZDA": "FORScan", "VOLVO": "VIDA", "TOYOTA": "Techstream"}
PROBA = ("fréquent", "possible", "plus rare")
DIFFICULTE = ("", "facile", "moyenne", "difficile", "atelier équipé")
SYSTEME = {"P": "moteur ou boîte de vitesses", "C": "châssis (freins, direction, suspension)", "B": "carrosserie et habitacle", "U": "réseau entre calculateurs"}
FAMILLE_P = {"0": "air, carburant et antipollution", "1": "mesure d'air et de carburant", "2": "injection", "3": "allumage ou ratés de combustion", "4": "antipollution",
             "5": "vitesse, ralenti et entrées auxiliaires", "6": "calculateur et ses sorties", "7": "boîte de vitesses", "8": "boîte de vitesses", "9": "boîte de vitesses"}


# Code de marque inconnu : systèmes à contrôler d'après sa famille (3e caractère), avec les contrôles des codes génériques.
# Le numéro lui-même ne suffit pas : P1xyz et P0xyz ne visent le même système qu'une fois sur cinq (vérifié sur 2 188 codes).
PISTES = {"0": (["MAF", "FUELTRIM", "O2"],) * 2, "1": (["MAF", "MAP", "REGP", "TPS"], ["MAF", "O2", "FUELTRIM", "TPS"]),
          "2": (["INJ", "REGP", "RAIL"], ["INJ", "FUELPUMP", "FUELTRIM"]), "3": (["GLOW", "CRANK", "CAM"], ["COIL", "MISFIRE", "KNOCK", "CRANK"]),
          "4": (["DPF", "EGR", "CAT", "ADBLUE"], ["CAT", "EVAP", "EGR", "AIRSEC"]), "5": (["THROTTLE", "TPS", "TURBO", "VSS"], ["IDLE", "THROTTLE", "VVT", "VSS"]),
          "6": (["VOLT", "REF", "ECU"],) * 2, "7": (["SHIFT", "GEARSPD", "GEARPOS"],) * 2, "8": (["SHIFT", "GEARPOS", "AWD"],) * 2, "9": (["SHIFT", "GEARSPD"],) * 2}
NOMS = {"MAF": "débitmètre d'air", "MAP": "pression d'admission", "REGP": "pression de carburant", "RAIL": "capteur de pression de rampe", "TPS": "pédale / papillon",
        "O2": "sonde lambda", "FUELTRIM": "richesse du mélange", "INJ": "injecteurs", "FUELPUMP": "pompe à carburant", "GLOW": "préchauffage", "CRANK": "capteur de vilebrequin",
        "CAM": "capteur d'arbre à cames", "COIL": "allumage", "MISFIRE": "ratés de combustion", "KNOCK": "cliquetis", "DPF": "filtre à particules", "EGR": "EGR",
        "CAT": "catalyseur", "ADBLUE": "AdBlue", "EVAP": "vapeurs d'essence", "AIRSEC": "air secondaire", "THROTTLE": "boîtier papillon", "TURBO": "commande de turbo",
        "VSS": "vitesse du véhicule", "IDLE": "ralenti", "VVT": "calage variable", "VOLT": "batterie et alimentation", "REF": "alimentation 5 V des capteurs", "ECU": "calculateur",
        "SHIFT": "électrovannes de boîte", "GEARSPD": "capteurs de vitesse de boîte", "GEARPOS": "position du levier", "AWD": "transmission intégrale"}


_FIN = [("Composant défectueux", "possible"), ("Calculateur (à vérifier en dernier)", "plus rare")]
ELECTRIQUE = {
    "ouvert": [("Connecteur débranché, desserré ou oxydé", "fréquent"), ("Fil coupé dans le faisceau", "fréquent")] + _FIN,
    "circuit": [("Connecteur débranché, desserré ou oxydé", "fréquent"), ("Fil coupé, usé ou en court-circuit", "fréquent")] + _FIN,
    "commande": [("Connecteur débranché, desserré ou oxydé", "fréquent"), ("Fil coupé, usé ou en court-circuit", "fréquent")] + _FIN,
    "bas": [("Fil de signal à la masse, ou alimentation absente", "fréquent"), ("Connecteur débranché ou oxydé", "fréquent")] + _FIN,
    "haut": [("Fil coupé, ou en contact avec le +", "fréquent"), ("Mauvaise masse ou connecteur oxydé", "fréquent")] + _FIN,
    "intermit": [("Faux contact dans un connecteur", "fréquent"), ("Faisceau qui frotte ou bouge", "fréquent")] + _FIN}


def sans_accent(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")


def groupe(marque):
    """Marque dite, lue dans le VIN ou clé -> clé de groupe ('' si inconnue)."""
    m = sans_accent(marque).strip()
    if str(marque or "").upper() in GROUPES:
        return str(marque).upper()
    mots = set(re.findall(r"[a-z]+", m))
    return next((k for k, (_, l) in GROUPES.items() if mots & (set(l.split()) - {"land", "benz"})), "")


class BaseDefauts:
    def __init__(self):
        lire = lambda n: json.loads((DONNEES / n).read_text(encoding="utf-8"))
        self.d = lire("dtc_fr.json")
        try:
            self.b = lire("dtc_base.json")
        except (OSError, ValueError):
            self.b = {}
        try:
            self.m = lire("dtc_marques.json").get("marques", {})
        except (OSError, ValueError):
            self.m = {}
        self.comp = self.b.get("composants") or self.d["composants"]
        self.grav = self.b.get("gravite") or self.d["gravite"]
        self.types = self.d["types"]
        self.codes = self.b.get("codes") or {}

    # ---------- une fiche ----------
    def _detail(self, f, comp, typ):
        C, T = self.comp.get(comp or "", {}), self.types.get(typ or "", {})
        f.update(composant=comp or "", type=typ or "", role=C.get("role", ""), explication=T.get("expl", ""), gravite=self.grav.get(comp or "", ""))
        # « mesurer à l'ohmmètre », « contrôler le fil » : jamais sur un airbag ni sur la haute tension
        danger = (comp or "") in ("AIRBAG", "SEATBELT", "SEATOCC", "PEDPROT", "HVBAT", "HVMOT", "HVCHG", "HVISO", "HYBSYS", "FUELCELL", "ALTFUEL")
        plus = [] if danger else [t for t in T.get("travaux", []) if t not in C.get("travaux", [])]
        f["travaux"] = (list(C.get("travaux", [])) + plus)[:8]
        return C

    def fiche(self, code, marque="", essence=False, vehicule=None):
        """Fiche complète. Champs d'origine conservés (libelle, composant, role, causes, travaux…) + niveau, symptomes, lies, difficulte."""
        brut = str(code or "").strip().upper()
        g = CODE.match(brut)
        if not g:
            return {"code": brut, "libelle": "Ce n'est pas un code défaut valide (exemple : P0299)", "composant": "", "type": "", "niveau": "inconnu",
                    "causes": [], "travaux": []}
        c, suf = g[1], g[2]
        grp = groupe(marque)
        f = {"code": c + (f"-{suf}" if suf else ""), "libelle": "Code non répertorié dans la base", "composant": "", "type": "", "marque": GROUPES[grp][0] if grp else ""}
        x = self.codes.get(c)
        k = (self.m.get(grp) or {}).get(c)
        if x:
            C = self._detail(f, x[1], x[2])
            cs, noms = [], self.b["causes"]
            for i, p in x[3]:
                cs.append({"texte": noms[i], "proba": PROBA[p]})
            f.update(libelle=x[0], niveau="sure", portee="Code générique : même sens sur toutes les marques",
                     causes_classees=cs, symptomes=[self.b["symptomes"][i] for i in x[4]],
                     voyant=bool(x[5] & 1), mode_degrade=bool(x[5] & 2), faisable=bool(x[5] & 4), difficulte=DIFFICULTE[x[6]],
                     lies=[{"code": y, "libelle": self.codes[y][0]} for y in x[7] if y in self.codes])
            f["causes"] = list(C.get("causes", [])) or [z["texte"] for z in cs]
        elif k:
            C = self._detail(f, k[1], k[2])
            if k[0]:
                f.update(libelle=k[0], niveau="probable", portee=f"Code propre à {GROUPES[grp][0]}" + (f" ({k[3]})" if grp == "PSA" else ""),
                         avertissement=f"Définition non officielle, à confirmer avec {OUTIL.get(grp, 'la valise de la marque')} : elle peut changer selon le calculateur.")
                f["causes"] = list(C.get("causes", []))
                if k[2] in ELECTRIQUE and f["composant"] not in ("AIRBAG", "SEATBELT"):      # défaut électrique : même ordre de recherche partout
                    f["causes_classees"] = [{"texte": t, "proba": x} for t, x in ELECTRIQUE[k[2]]]
            else:
                f.update(libelle="Libellé trouvé en anglais seulement : " + k[3], niveau="probable", causes=[],
                         travaux=[], role="", explication="", gravite="", portee=f"Code propre à {GROUPES[grp][0]}",
                         avertissement=f"Je ne le traduis pas pour ne pas me tromper. À confirmer avec {OUTIL.get(grp, 'la valise de la marque')}.")
        else:
            f.update(self._inconnu(c, grp))
        if c in self.d["codes"] and not x:                      # ancienne base : secours si la nouvelle manque
            lib, comp, typ = (self.d["codes"][c] + [None, None])[:3]
            C = self._detail(f, comp, typ)
            f.update(libelle=lib, niveau="sure", causes=C.get("causes", []))
        if suf and suf != "00":
            f["precision"] = (self.b.get("sous_type") or {}).get(suf) or "précision propre au calculateur"
        for cle, v in self.d["vehicules"].items():              # remarques vécues, seulement pour la bonne famille de voiture
            if c in v.get("notes", {}) and (cle == vehicule or (vehicule is None and grp == {"alfa_19jtdm": "FIAT", "lancia_20mj": "FIAT", "vag_16tdi": "VAG"}.get(cle))):
                f["note_vehicule"], f["note_nom"] = v["notes"][c], v["nom"]
                break
        if essence:
            for z in ("role", "gravite"):
                f[z] = f.get(z, "").replace("du gazole", "du carburant").replace("le gazole", "le carburant").replace("gazole", "carburant")
            for z in ("causes", "travaux"):
                f[z] = [t.replace("gazole", "carburant") for t in f.get(z, [])]
        return f

    def _inconnu(self, c, grp):
        constructeur = c[1] == "1" or (c[0] == "P" and c[1] == "3" and c[2] in "0123") or (c[0] in "CBU" and c[1] in "12")
        quoi = SYSTEME[c[0]] + (f", famille « {FAMILLE_P[c[2]]} »" if c[0] == "P" and c[2] in FAMILLE_P else "")
        if not constructeur:
            return {"niveau": "inconnu", "libelle": "Code normalisé réservé ou non défini", "portee": f"Système : {quoi}", "causes": [], "travaux": [],
                    "avertissement": "Relis le code : une erreur de lecture est probable. S'il revient, note-le avec l'outil de la marque."}
        autres = [GROUPES[k][0] for k, v in self.m.items() if c in v and k != grp]
        return {"niveau": "inconnu", "libelle": "Code propre au constructeur, définition non connue de MapGab", "causes": [],
                "portee": f"Système : {quoi}. Son sens change d'une marque à l'autre.",
                "travaux": [f"Lire le libellé avec {OUTIL.get(grp, 'la valise de la marque')}", "Traiter d'abord les codes génériques affichés avec lui",
                            "Effacer, rouler, et relire : un code qui ne revient pas était ancien"],
                "avertissement": (("Choisis la marque pour chercher sa définition. " if not grp else "") +
                                  (f"Ce numéro existe chez {', '.join(autres[:4])}, mais ça ne vaut pas forcément pour cette voiture." if autres else "")).strip()}

    # ---------- piste générique pour un code de marque inconnu ----------
    def piste(self, f, voisins=(), mots="", essence=False):
        """Ajoute une aide générique à une fiche inconnue, de la preuve la plus solide à la plus faible. Jamais présentée comme la définition."""
        c = f["code"][:5]
        if f.get("niveau") != "inconnu" or not CODE.match(c) or (c[0] == "P" and c[1] != "1" and not (c[1] == "3" and c[2] in "0123")):
            return f
        def poser(fiab, texte, fam):
            t = []
            for k in fam:
                t += [x for x in self.comp.get(k, {}).get("travaux", [])[:6 if len(fam) == 1 else 2] if x not in t]
            danger = " ".join(dict.fromkeys(self.grav.get(k, "") for k in fam if "DANGER" in self.grav.get(k, "")))
            t = [x.replace("gazole", "carburant") for x in t] if essence else t
            f["piste"] = {"fiabilite": fiab, "texte": texte + (" " + danger if danger else ""), "travaux": t[:8]}
            return f
        # 1) le libellé lu sur un autre appareil : le système est connu, la fiche générique s'applique
        if mots:
            r = self.chercher(mots, maxi=1)
            if r:
                x = self.codes[r[0]["code"]]
                return poser("bonne", f"D'après le libellé que tu donnes, le système touché est : {NOMS.get(x[1], x[0].split(' – ')[0])}. Ses contrôles génériques s'appliquent.", [x[1]])
        fam = PISTES.get(c[2], ([], []))[1 if essence else 0] if c[0] == "P" else []
        # 2) un code générique est présent en même temps, sur un système de la même famille
        proches = [v for v in dict.fromkeys(str(x).upper()[:5] for x in voisins) if v != c and v in self.codes and self.codes[v][1] in set(PISTES.get(c[2], ([], []))[0]) | set(fam)]
        if proches:
            v = proches[0]
            return poser("bonne", f"{v} ({self.codes[v][0]}) est présent en même temps et touche la même famille : traite-le d'abord, {c} peut en être la conséquence ou le détail.",
                         [self.codes[v][1]])
        # 3) seulement la famille du code : liste de systèmes à contrôler
        if fam:
            return poser("faible", "Seule la famille du code est connue. Systèmes à contrôler, avec les contrôles génériques : " + ", ".join(NOMS[k] for k in fam) + ".", fam)
        return f

    # ---------- recherche ----------
    def chercher(self, texte, marque="", maxi=40, essence=False):
        """Codes (un ou plusieurs) ou mots en français : « P0299 P0401 », « capteur pression fap »."""
        t = str(texte or "").strip()
        codes = [c for c in re.split(r"[\s,;/]+", t.upper()) if CODE.match(c)]
        if codes:
            reste = " ".join(x for x in re.split(r"[\s,;/]+", t) if not CODE.match(x.upper())) if len(set(codes)) == 1 else ""
            return [self.piste(self.fiche(c, marque, essence), codes, reste, essence) for c in dict.fromkeys(codes)][:maxi]
        mots = [m for m in re.findall(r"[a-z0-9]+", sans_accent(t)) if len(m) > 2 or m.isdigit()]
        mots = [m.rstrip("s") if len(m) > 4 else m for m in mots if m not in ("les", "des", "une", "sur", "pour", "avec", "dans", "code", "defaut", "probleme")]
        if not mots:
            return []
        if not hasattr(self, "_index"):
            self._index = [(c, sans_accent(v[0]) + (" fap" if "filtre a particules" in sans_accent(v[0]) else "")) for c, v in self.codes.items()]
        ordre = {"P0": 0, "P2": 1, "C0": 2, "U0": 3, "B0": 4}
        l = [(ordre.get(c[:2], 5), len(x), c) for c, x in self._index if all(m in x for m in mots)]
        grp = groupe(marque)
        l += [(-1, len(v[0]), c) for c, v in (self.m.get(grp) or {}).items() if v[0] and all(m in sans_accent(v[0]) for m in mots)]
        return [{"code": c, "libelle": f["libelle"], "niveau": f["niveau"], "gravite": f.get("gravite", "")}
                for _, _, c in sorted(l)[:maxi] for f in [self.fiche(c, marque)]]

    def ensemble(self, codes):
        """Plusieurs codes ensemble : par lequel commencer. Alimentation et masse d'abord, réseau et conséquences ensuite."""
        l = [c for c in dict.fromkeys(str(x).upper()[:5] for x in codes) if c in self.codes]
        if len(l) < 2:
            return ""
        fam = {c: self.codes[c][1] for c in l}
        dit = lambda t: ", ".join(t[:4])
        volt = [c for c in l if fam[c] in ("VOLT", "ALT", "IGNSW")]
        ref = [c for c in l if fam[c] == "REF"]
        res = [c for c in l if c[0] == "U"]
        if volt:
            return f"Commence par {dit(volt)} : une batterie faible ou une mauvaise alimentation crée souvent les autres codes."
        if ref:
            return f"Commence par {dit(ref)} : plusieurs capteurs partagent cette alimentation 5 V, un seul en court-circuit peut tous les fausser."
        if len(res) >= 3:
            return f"{len(res)} codes réseau ensemble ({dit(res)}…) : contrôle d'abord batterie, masses et le bus CAN, avant de soupçonner un calculateur."
        nb = {c: sum(c in [y for y in self.codes[o][7]] for o in l if o != c) for c in l}
        k = max(l, key=lambda c: (nb[c], -l.index(c)))
        groupes = {}
        for c in l:
            groupes.setdefault(fam[c], []).append(c)
        g = max(groupes.values(), key=len)
        if len(g) >= 2:
            return f"{dit(g)} touchent le même système : cherche une cause commune (connecteur, faisceau, fuite) avant de changer une pièce."
        return f"{k} est lié à d'autres codes présents : commence par lui." if nb[k] else ""

    def nombre(self):
        return {"generiques": len(self.codes), "constructeur": sum(1 for v in self.m.values() for x in v.values() if x[0])}


def regrouper(lst):
    """Le même code lu en « mémorisé », « en attente » et « permanent » : une seule ligne, tous les états."""
    out = {}
    for d in lst:
        k = (d["code"], d.get("source"))
        if k in out:
            s = out[k]["statut"].split(", ")
            out[k]["statut"] = ", ".join(dict.fromkeys(s + [d.get("statut", "")]))
        else:
            out[k] = dict(d)
    return list(out.values())
