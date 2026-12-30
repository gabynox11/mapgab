"""Lecture des logs de tous les logiciels de diag : formats réels reproduits (VCDS, Car Scanner, Torque, Haltech…)."""
import gzip
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mapgab import identlog, lecture_log as LL, limites  # noqa: E402
from mapgab.diag import gestion as DG  # noqa: E402

ok = ko = 0


def verifie(nom, cond):
    global ok, ko
    ok, ko = ok + bool(cond), ko + (not cond)
    if not cond:
        print("ÉCHEC :", nom)


T = Path(tempfile.mkdtemp())


def lit(texte, nom="a.csv", enc="utf-8"):
    p = T / nom
    p.write_bytes(texte.encode(enc) if isinstance(texte, str) else texte)
    return LL.lire(p)


def col(L, nom):
    return L["donnees"][L["colonnes"].index(nom)]


def refuse(texte, mot, nom="a.csv"):
    try:
        lit(texte, nom)
    except LL.ErreurLog as e:
        return mot in str(e)
    return False


# ---- VCDS, blocs de valeurs (un temps par groupe) ----
V = """Wednesday,30,December,2026,18:20:11:00000-VCID:XXXX,VCDS Version: Release 24.7.0,Data version: 20240715 DS356.3
03D 906 032 A,,1.2l/2V SIMOS3   1501,
,,G001,F0,,,,,G002,F0,,
,Group A:,'003,,,,Group B:,'031,,Group C:,Not Running
,,Engine Speed,Air Mass,Throttle Valve Angle,Ignition,,Lambda Factor,Lambda Factor,,
,TIME,,,,Timing Angle,TIME,,,TIME,
Marker,STAMP, /min, g/s, °, °BTDC,STAMP,,,STAMP,
""" + "".join(f",{i * .7:.2f},{1000 + i * 400},{3 + i * 3}.1,{5 + i * 8}.0,{10 + i}.5,{i * .7 + .35:.2f},{.9 + .01 * i:.2f},0.95,,\n" for i in range(9))
L = lit(V)
verifie("VCDS reconnu", L["source"] == "VCDS")
verifie("VCDS : noms et unités", all(c in L["colonnes"] for c in ("Régime moteur (tr/min)", "Débit d'air mesuré (g/s)", "Position papillon (°)", "Avance allumage (°)")))
verifie("VCDS groupe 031 : mesure puis consigne", col(L, "Lambda mesuré")[4] != .95 and col(L, "Lambda demandé")[4] == .95)
verifie("VCDS : groupe B ramené à l'heure du groupe A", abs(col(L, "Lambda mesuré")[4] - .935) < .001)
verifie("VCDS : temps", L["donnees"][0][:3] == [0, .7, 1.4])

G = "Montag,04,Mai,2026,10:00:00:1-VCID:1\nGruppe A:,'011,,,\n,Motordrehzahl,Ladedruck,Ladedruck,Tastverhältnis\n,(G28),(Soll),(Ist),\nZEIT,,,,\nSTEMPEL,/min,mbar,mbar,%\n" \
    + "".join(f"{i * .3:.2f},{1500 + i * 300},{1400 + i * 100}.0,{1350 + i * 100}.0,{60 - i}.2\n" for i in range(8))
L = lit(G, enc="cp1252")
verifie("VCDS allemand : consigne et mesure turbo", col(L, "Pression turbo demandée (mbar)")[0] == 1400 and col(L, "Pression turbo mesurée (mbar)")[0] == 1350)
verifie("VCDS allemand : régime", col(L, "Régime moteur (tr/min)")[1] == 1800)

F = "Mercredi,30,Décembre,2026,18:00:00:1-VCID:1\n,,G011,F0,,\n,Groupe A:,'011,,,\n,,Régime moteur,Pression de suralim. (consigne),Pression de suralim. (réelle),\n,TEMPS,,,,\nMarqueur,,/min,mbar,mbar,\n" \
    + "".join(f",{i * .3:.2f},{1500 + i * 300},{1400 + i * 100},{1350 + i * 100},\n" for i in range(8))
L = lit(F)
verifie("VCDS français", col(L, "Pression turbo demandée (mbar)")[0] == 1400 and col(L, "Pression turbo mesurée (mbar)")[0] == 1350 and L["colonnes"][0] == "Temps (s)")

# ---- VCDS, valeurs avancées (un temps par valeur, UDS) ----
U = """onsdag,18,September,2024,17:49:59:31137-VCID:74B1-8020,VCDS Version: Release 24.7.0 (x64),Data version: 20240715 DS356.3
04L 906 021 EM,ADVMB,R4 2.0L EDC H22 8151,
,,G004,F0,G016,F0,G024,F0,G410,F0,G457,F0
Markering,TIDS-,Loc. IDE00021,TIDS-,Loc. IDE00100,TIDS-,Loc. IDE00190,TIDS-,Loc. IDE00191,TIDS-,Loc. ENG107569
,STÄMPEL,Engine RPM,STÄMPEL,Engine torque,STÄMPEL,Charge air pressure: specified value,STÄMPEL,Charge air pressure: actual value,STÄMPEL,Main_injection_quantity
,, /min,, Nm,, hPa,, hPa,, mg/stroke
""" + "".join(f",{i + .18:.2f},{2265 + i * 100},{i + .21:.2f},249.4,{i + .24:.2f},{2092 + i},{i + .04:.2f},{2000 + i * 10},{i + .14:.2f},42.42\n" for i in range(7))
L = lit(U)
verifie("VCDS UDS : 5 valeurs reconnues", len(L["reconnus"]) == 5 and not L["inconnus"])
verifie("VCDS UDS : valeurs ramenées au même instant", abs(col(L, "Pression turbo mesurée (mbar)")[2] - 2021.4) < .01)
verifie("VCDS UDS : unités", col(L, "Pression turbo demandée (mbar)")[0] == 2092 and "Quantité injection principale (mg/coup)" in L["colonnes"])
verifie("relevé fixe VCDS refusé", refuse("03G-906-021-DP --- Engine\nVCDS Version: Release 10.6.0\n1, 1, Engine Speed, (G28), 819 /min, RPM\n1, 2, Load, , 20 %, x\n2, 1, Engine Speed, (G28), 819 /min, RPM\n2, 2, Load, , 20 %, x\n", "relevé fixe"))

# ---- autres logiciels ----
C = '"SECONDS";"PID";"VALUE";"UNITS"\n' + "".join(f'"{50000 + i * .5}";"Engine RPM";"{900 + i * 50},5";"rpm"\n"{50000.2 + i * .5}";"Boost";"{i / 20 - .4:.3f}";"bar"\n' for i in range(30))
L = lit(C)
verifie("Car Scanner : une ligne par mesure", L["source"] == "Car Scanner" and col(L, "Régime moteur (tr/min)")[2] == 1000.5 and len(L["donnees"][0]) == 30)
verifie("pression relative -> absolue", 600 < col(L, "Pression turbo mesurée (mbar)")[1] < 700)
L = lit("Time (msec);Engine Speed (rpm);Manifold Absolute Pressure (psi);AFR\n" + "".join(f"{i * 200};{900 + i};14,7;14,7\n" for i in range(9)))
verifie("millisecondes, virgule décimale, psi, AFR", L["donnees"][0][5] == 1 and round(col(L, "Pression turbo mesurée (mbar)")[0]) == 1014 and col(L, "Lambda mesuré")[0] == 1)
L = lit("GPS Time, Device Time, Longitude, Latitude,Engine RPM(rpm),Engine Coolant Temperature(°F)\n" + "".join(
    f"Thu Oct 22 16:23:{10 + i} GMT 2026,22-Oct-2026 16:23:{10 + i}.500,2.1,43.6,{900 + i},{'-' if i == 3 else 212}\n" for i in range(9)))
verifie("Torque : dates, °F, case vide", L["donnees"][0][4] == 4 and col(L, "Température liquide (°C)")[3] == 100)
verifie("position GPS jamais gardée", not any("itude" in c for c in L["colonnes"]))
L = lit("%DataLog%\nDataLogVersion : 1.1\nChannel : RPM\nID : 1\nType : EngineSpeed\nChannel : Coolant Temperature\nID : 2\nType : Temperature\n"
        + "".join(f"14:21:52.{i}00,{1000 + i},3631\n" for i in range(9)))
verifie("Haltech", col(L, "Régime moteur (tr/min)")[1] == 1001 and abs(col(L, "Température liquide (°C)")[0] - 89.95) < .01)
L = lit("Time\tRPM\tPW\tFoo\nsec\trpm\tms\tbar\n" + "".join(f"{i / 10}\t{900 + i}\t{2 + i / 10}\t{i}\n" for i in range(9)), "a.msl")
verifie("ligne d'unités séparée ; inconnu gardé tel quel", "Temps d'injection (ms)" in L["colonnes"] and "Foo (bar)" in L["colonnes"] and len(L["inconnus"]) == 1)
S = "RPM,Boost,Boost\n" + "".join(f"{900 + i},{1000 + i},{1100 + i}\n" for i in range(9))
L = lit("Time (s)," + S.replace("\n", "\n0,", 0).split("\n")[0] + "\n" + "".join(f"{i},{l}\n" for i, l in enumerate(S.split("\n")[1:-1])))
verifie("deux colonnes de même nom : pas de devinette", not any("turbo" in c for c in L["colonnes"]) and any("deux fois" in r for r in L["remarques"]))
txt = ("Time (s),RPM\n" + "".join(f"{i},{900 + i}\n" for i in range(9))).encode()
verifie("gz", len(lit(gzip.compress(txt), "a.csv.gz")["donnees"][0]) == 9)
with zipfile.ZipFile(T / "a.zip", "w") as z:
    z.writestr("dossier/log.csv", txt)
verifie("zip", LL.lire(T / "a.zip")["colonnes"] == ["Temps (s)", "Régime moteur (tr/min)"])
verifie("UTF-16", len(lit(txt.decode(), enc="utf-16")["donnees"]) == 2)
x = "".join(f'<row r="{i + 1}"><c r="A{i + 1}"><v>{i / 2}</v></c><c r="C{i + 1}"><v>{800 + i}</v></c></row>' for i in range(1, 9))
with zipfile.ZipFile(T / "a.xlsx", "w") as z:
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    z.writestr("xl/workbook.xml", f"<workbook {ns}/>")
    z.writestr("xl/sharedStrings.xml", f"<sst {ns}><si><t>Time (s)</t></si><si><t>Engine RPM</t></si></sst>")
    z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>{x}</sheetData></worksheet>')
verifie("Excel", col(LL.lire(T / "a.xlsx"), "Régime moteur (tr/min)")[0] == 801)

# ---- refus clairs ----
verifie("format fermé : dit quoi faire", refuse(b"xx", "Race Studio", "a.xrk"))
verifie("binaire", refuse(b"\x01\0\x02\x03" * 400, "format fermé"))
verifie("texte quelconque", refuse("bonjour\nceci est une lettre\nsans mesures\nfin\n", "log"))
verifie("vide", refuse("", "vide"))

# ---- la suite de MapGab s'en sert ----
M = "\ufeffTemps (s);Régime moteur (tr/min);Position pédale accélérateur (%);Pression turbo demandée (mbar);Pression turbo mesurée (mbar)\n" + "".join(f"{i}.92;{1500 + i * 9}.0;100.0;2000;{1990 + i}\n" for i in range(20))
(T / "m.csv").write_text(M, encoding="utf-8")
A = DG.lire_log(T / "m.csv")
verifie("log MapGab : inchangé", A["colonnes"] == M[1:].split("\n")[0].split(";") and A["donnees"][0][:2] == [0, 1] and A["donnees"][4][3] == 1993)
L = lit(U)
LL.ecrire(L, T / "Log VCDS converti.csv")                       # le nom du fichier ne change rien à la lecture
B = DG.lire_log(T / "Log VCDS converti.csv")
verifie("converti puis relu : identique", B["colonnes"] == L["colonnes"] and np.allclose(B["donnees"][3], L["donnees"][3]))
verifie("contrôle des limites : colonnes trouvées", limites._col(B, "turbo_cons") is not None and limites._col(B, "regime") is not None)
verifie("identification : consigne turbo trouvée", any(any(m in c.lower() for m in identlog.CIBLES[0][1]) for c in B["colonnes"]))
print(f"{ok}/{ok + ko} réussis")
sys.exit(1 if ko else 0)
