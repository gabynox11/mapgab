"""Un moteur sans turbo, sans rampe ou à essence ne se voit jamais demander un log sur une pièce qu'il n'a pas."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mapgab import base_vehicules as BV, guide, identlog as I, motorisation as M, reperes as R  # noqa: E402

V = lambda ma, mo, m, c=None: dict(marque=ma, modele=mo, moteur=m, cylindree=c)
T = lambda carb, v, ecu: M.type_moteur(carb, v, ecu)
nums = lambda t, s="4": [l["numero"] for l in I.plan_stage(s, set(), moteur=t)["logs"]]

fabia = T("essence", V("SKODA", "FABIA", "1.2 essence", 1900), "SIMOS3")
assert fabia == {"carburant": "essence", "turbo": False, "directe": False}, fabia
assert nums(fabia) == [1, 2] and I.plan_stage("4", set(), moteur=fabia)["manque"] == ["demande_conducteur", "limiteur_couple"]
assert [e["numero"] for c in I.plan_seul(set(), moteur=fabia)["categories"] for e in c["etapes"]] == [1, 2, 7]
assert [e["numero"] for e in filter(None, (M.adapter(x, fabia) for x in guide.ETAPES))] == [101, 1, 2]
assert T("essence", V("SKODA", "FABIA", "1.2 TSI", 1200), "SIMOS10")["turbo"] is True
assert nums(T("essence", V("VOLKSWAGEN", "GOLF", "2.0 TFSI", 2000), "MED9.1")) == [1, 2, 4, 5]
assert nums(T("essence", V("AUDI", "A3", "1.8T", 1800), "ME7.5")) == [1, 2, 4]
assert T("essence", {}, "SIMOS3")["turbo"] is None and 4 in nums(T("essence", {}, "SIMOS3"))       # doute : rien n'est retiré
for v, ecu in ((V("ALFA ROMEO", "GT", "1.9 JTDM", 1900), "EDC16C39"), (V("VOLKSWAGEN", "GOLF 6", "1.6 TDI", 1600), "SIMOS PCR2.1")):
    d = T("diesel", v, ecu)
    assert nums(d) == [1, 2, 3, 4, 5] == nums(None) and not M.note(d)                              # diesel turbo : inchangé
assert R.essence("SIMOS3") and not R.essence("SIMOS PCR2.1") and not R.essence("EDC16C39")
assert BV.versions("SKODA", "FABIA", 1200, None, "essence")
print("motorisation : tout est bon")
