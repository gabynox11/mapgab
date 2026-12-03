"""Ligne de commande : python -m mapgab.cli <commande> ..."""
import argparse, json

_FR = {"usage: ": "utilisation : ", "positional arguments": "arguments positionnels",
       "options": "options", "show this help message and exit": "affiche cette aide et quitte",
       "the following arguments are required: %s": "arguments obligatoires manquants : %s",
       "invalid choice: %(value)r (choose from %(choices)s)": "choix invalide : %(value)r (choix possibles : %(choices)s)",
       "%(prog)s: error: %(message)s\n": "%(prog)s : erreur : %(message)s\n"}
argparse._ = lambda t: _FR.get(t, t)
from pathlib import Path
from . import detect, maps, analyse, ia

def main():
    p = argparse.ArgumentParser(prog="mapgab", description="MapGab — analyse de fichiers calculateur (100 % local)")
    s = p.add_subparsers(dest="cmd", required=True, title="commandes", metavar="commande")
    s.add_parser("id", help="identifier le calculateur").add_argument("bin")
    c = s.add_parser("cartes", help="lister les cartes"); c.add_argument("bin"); c.add_argument("--courbes", action="store_true")
    c = s.add_parser("comparer", help="comparer ori / modifié"); c.add_argument("ori"); c.add_argument("mod")
    c = s.add_parser("apprendre", help="apprendre une paire ori / modifié"); c.add_argument("ori"); c.add_argument("mod"); c.add_argument("etiquette"); c.add_argument("--stage", default="1")
    c = s.add_parser("concordances", help="chercher les concordances"); c.add_argument("bin"); c.add_argument("--etiquette")
    s.add_parser("chat", help="discuter avec l\'assistant IA")
    a = p.parse_args()
    out = None
    if a.cmd == "id": out = detect.identifier(a.bin)
    elif a.cmd == "cartes":
        out = [c.resume() for c in maps.trouver_cartes(Path(a.bin).read_bytes(), courbes=a.courbes)]
    elif a.cmd == "comparer": out = analyse.comparer(a.ori, a.mod)
    elif a.cmd == "apprendre": out = analyse.apprendre_paire(a.ori, a.mod, a.etiquette, a.stage)
    elif a.cmd == "concordances":
        out = [{k: v for k, v in x.items() if not k.startswith("_")} for x in analyse.proposer_depuis_bib(a.bin, a.etiquette)]
    elif a.cmd == "chat":
        h = []
        while True:
            q = input("\nToi > ").strip()
            if q in ("", "q", "quit"): break
            r = ia.discuter(h, q); print("\nMapGab >", r)
            h += [{"role": "user", "content": q}, {"role": "assistant", "content": r}]
        return
    print(json.dumps(out, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
