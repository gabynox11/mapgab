"""Tests de la base universelle sur une base temporaire (n'altère pas donnees/)."""
import os, sys, struct, tempfile
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mapgab_import as I, mapgab_base as B

tmp = Path(tempfile.mkdtemp())
# 1) définition RomRaider minimale avec identifiant interne
(tmp / "defs.xml").write_text('''<roms><rom><romid><xmlid>TEST1234</xmlid><internalidaddress>2000</internalidaddress>
<internalidstring>TEST1234</internalidstring><make>Marque</make><model>Modele</model><memmodel>SH7058</memmodel></romid>
<table type="3D" name="Target Boost" category="Boost" storagetype="uint16" endian="big" sizex="4" sizey="3" storageaddress="0x1010">
 <scaling units="bar" expression="x*0.001"/>
 <table type="X Axis" name="RPM" storagetype="uint16" storageaddress="0x1000"><scaling units="rpm" expression="x"/></table>
 <table type="Y Axis" name="Load" storagetype="uint16" storageaddress="0x1008"><scaling units="g/rev" expression="x*0.01"/></table>
</table></rom></roms>''', encoding="utf-8")
data = bytearray(0x4000)
data[0x2000:0x2008] = b"TEST1234"
data[0x1000:0x1008] = struct.pack(">4H", 1000, 2000, 4000, 6000)
data[0x1008:0x100E] = struct.pack(">3H", 50, 100, 200)
data[0x1010:0x1028] = struct.pack(">12H", *range(1000, 2200, 100))
cx = B.connexion(tmp / "t.db")
assert B.importer([str(tmp / "defs.xml")], cx) == 1
r = B.chercher(bytes(data), cx)
assert r and r[0]["methode"] == "identifiant interne" and r[0]["score"] >= 0.9, r
l = B.cartes_de(cx, r[0]["calib"])[0]
assert l["role"] == "turbo_suralimentation", l["role"]
c = B.lire_carte(bytes(data), l)
assert c["axe_x"] == [1000, 2000, 4000, 6000] and abs(c["valeurs"][0][0] - 1.0) < 1e-9, c
print("RomRaider + identifiant interne : OK")
# 2) A2L
(tmp / "t.a2l").write_text('''/begin PROJECT P "" /begin MODULE EDC17C46 ""
/begin COMPU_METHOD CM_Nm "" RAT_FUNC "%6.1" "Nm" COEFFS 0 10 0 0 0 1 /end COMPU_METHOD
/begin RECORD_LAYOUT RL FNC_VALUES 1 SWORD ROW_DIR DIRECT /end RECORD_LAYOUT
/begin CHARACTERISTIC EngPrt_trqAPSLim_MAP "lim" VALUE 0x80001000 RL 0 CM_Nm 0 500 /end CHARACTERISTIC
/end MODULE /end PROJECT''', encoding="utf-8")
a = I.lire_a2l(tmp / "t.a2l")
assert a.decalage_adresse == 0x80000000 and a.definitions[0].adresse == 0x1000
assert B.role(a.definitions[0].nom, a.definitions[0].symbole)[:2] == ("couple", True)
assert B.appliquer(a.definitions[0].equation, 1230) == 123.0
print("A2L : OK")
# 3) évaluateur sûr
assert B.appliquer("__import__('os')", 1) is None
assert B.appliquer("14.7/(1+x*.0078125)", 0) == 14.7
print("Équations : OK")
print("TOUS LES TESTS PASSENT")
