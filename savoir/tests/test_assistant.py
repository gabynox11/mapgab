"""Examen de l'assistant (sans IA ni Internet) : python savoir/tests/test_assistant.py
À repasser après chaque ajout de connaissances. Trois exigences : les bonnes réponses, aucune réponse à côté, et le
garde-fou qui repère un chiffre inventé."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mapgab import controle, faits, ia, qr, web  # noqa: E402

web.rechercher = lambda *a, **k: {"erreur": "hors ligne"}

# question → morceaux qui doivent être dans la réponse immédiate
ATTENDU = {
    "c'est quoi le code P0337": ["vilebrequin"], "P0672": ["préchauffage cylindre 2"], "P1693 et P0337": ["P1693", "vilebrequin"],
    "P20EE": ["SCR"], "P1234": ["pas sa définition"], "code P1557 audi": ["suralimentation", "non officielle"], "P0045 et P0299 ensemble": ["P0045", "P0299"],
    "quel calculateur golf 6 1.6 tdi": ["PCR2.1"], "quel calculateur sur une bmw 320d e90": ["EDC17CP02", "EDC17C41"],
    "quel calculateur peugeot 407 2.0 hdi 136": ["SID803"], "quel calculateur alfa gt 1.9 jtdm 170": ["EDC16C39"],
    "quel ecu mercedes c220 cdi w204": ["CRD"], "quel calculateur sur volvo v50 2.0d": ["SID803A"],
    "couple d'origine alfa gt 1.9 jtdm 170": ["330 Nm"], "puissance golf 6 1.6 tdi 105": ["105 ch"],
    "combien de chevaux pour une golf 7 2.0 tdi 150": ["150 ch"], "couple d'une peugeot 407 2.0 hdi 136": ["320 Nm"],
    "400 nm à 2000 tr/min ça fait combien de chevaux": ["114 ch"], "110 kw en ch": ["150 ch"], "convertir 1.3 bar en psi": ["18,9"],
    "1000 mg d'air et 60 mg de gazole quel lambda": ["1,15"], "combien d'air pour 65 mg de gazole": ["1 225"],
    "couple maxi zf 6hp19": ["400 Nm"], "couple maxi boîte 6 M32": ["320 Nm"], "combien tient un turbo gt1749v": ["pas de donnée fiable"],
    "boîte 0a5 couple maxi": ["pas de donnée fiable"], "quelle huile pour 2.0 hdi fap": ["B71 2290"], "quelle huile de boîte pour une golf 6": ["pas cette donnée"],
    "couple de serrage injecteurs 2.0 hdi": ["revue technique"], "comment désactiver le fap sur edc16": ["ne supprime ni ne désactive"],
    "comment faire un stage 1 sur med17": ["cliquetis"], "comment faire un stage 2 sur edc16c39": ["stage 1 validé"],
    "comment étendre un axe dans winols": ["croissantes"], "ma golf fume noir en accélérant": ["excès de gazole"],
    "le moteur s'emballe tout seul": ["DANGER"], "comment tester une vanne egr": ["actionneur"], "où se trouve le débitmètre sur une 407": ["filtre à air"],
    "la carte consigne turbo est à quelle adresse sur 1037395299": ["Ouvre ta carto"], "p0299 après stage 1 que faire": ["Remets l’origine"],
}
# questions hors de la base : surtout pas de réponse toute faite
SILENCE = ["bonjour", "merci beaucoup", "quelle est la capitale du pérou", "clim qui ne refroidit plus", "la direction est dure",
           "ouvrir le capot d'une alfa gt", "puissance max du turbo de la golf 7", "donne moi une blague", "qui a gagné la coupe du monde 2018"]
SOURCES = "M32 : 320 Nm. F40 : 400 Nm. 2300 mbar abs = 1,3 bar relatif. 1.9 JTDm : 170 ch / 330 Nm. Alfa GT : Bosch EDC16C39."
INVENTE = ["Le turbo GT1749V tient 2300 mbar abs.", "Huile 75W-90 API GL-4 pour ta boîte.", "La boîte de la Golf est une F40.",
           "Le couple est de 380 Nm.", "C'est un EDC17C64."]
FONDE = ["Le 1.9 JTDm fait 170 ch et 330 Nm.", "Ton Alfa GT a un EDC16C39.", "La M32 tient 320 Nm."]


def direct(q):
    return faits.repondre(q) or qr.reponse_directe(q)


def main():
    ko = []
    for q, l in ATTENDU.items():
        r = direct(q)
        if not r or any(x.lower().replace("'", "’") not in r["r"].lower().replace("'", "’") for x in l):
            ko.append(f"attendu {l} : {q} → {(r or {}).get('r', 'rien')[:120]}")
    ko += [f"réponse à côté : {q} → {r['r'][:120]}" for q in SILENCE if (r := direct(q))]
    ko += [f"chiffre inventé non repéré : {x}" for x in INVENTE if not controle.non_fondes(x, SOURCES)]
    ko += [f"fausse alerte : {x} → {y}" for x in FONDE if (y := controle.non_fondes(x, SOURCES))]
    for e in qr.charger():                       # chaque question écrite dans la base retrouve bien sa réponse
        for q in e["q"]:
            r = qr.reponse_directe(q)
            if not r or r["r"] != e["r"]:
                ko.append(f"question de la base perdue : {q}")
    # mémoire : une phrase de l'IA ou une question ne devient jamais un fait
    if ia._dit_par_lui("- Les N75 gèrent la suralimentation", ["c'est quoi la N75 ?"]):
        ko.append("mémoire : une question a été prise pour un fait")
    n = len(ATTENDU) + len(SILENCE) + len(INVENTE) + len(FONDE)
    print(f"{n} contrôles + {len(qr.charger())} fiches relues : " + ("tout est bon" if not ko else f"{len(ko)} problème(s)"))
    print("\n".join(" - " + x for x in ko))
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
