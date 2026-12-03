import sys, struct, random, os, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mapgab_savoir as M
if not (M.DOSSIER_DONNEES / "regles_maps_vagedcsuite.json").exists():
    import pytest
    pytest.skip("données VAGEDCSuite / me7-tools absentes (non livrées : licence non claire)", allow_module_level=True)
T = lambda n: os.path.join(tempfile.gettempdir(), n)
random.seed(1)
def be(v): return b''.join(struct.pack('>H', x) for x in v)
def le(v): return b''.join(struct.pack('<H', x) for x in v)
# ---- EDC16C39 synthétique 2 Mo
d = bytearray(b'\xff' * 0x200000)
a = 0x1C0000
d[a+0x10:a+0x1a] = b'1037377778'; d[a+0x3d:a+0x40] = b'\xde\xca\xfe'
s = b'EDC16C39/009/C456/ /010000_000/'; d[a+0x601:a+0x601+len(s)] = s
d[0x1C1000:0x1C100A] = b'0281012298'
plants = {}
def plant(off, nx, ny, ax, ay, cells):
    blob = be([nx, ny]) + be(ax) + be(ay) + be(cells)
    d[off:off+len(blob)] = blob
    return off + 4 + 2*nx + 2*ny
plants['limiteur'] = plant(0x1D0000, 4, 20, [900,950,1000,1013], list(range(1000,5000,200)), [random.randint(3000,6000) for _ in range(80)])
plants['volonte'] = plant(0x1D1000, 16, 8, list(range(0,10000,625)), list(range(1000,5000,500)), [random.randint(0,6000) for _ in range(128)])
plants['fumee'] = plant(0x1D2000, 16, 12, list(range(500,4500,250)), list(range(1000,3400,200)), [random.randint(0,6000) for _ in range(192)])
open(T('edc16c39_synth.bin'),'wb').write(d)
r = M.analyser(T('edc16c39_synth.bin'))
i = r['identite']
assert i['famille'] == 'EDC16C39', i['famille']
assert i['logiciel'] == '1037377778' and i['numero_bosch'] == '0281012298'
assert i['boutisme'] == 'big' and i['carburant'] == 'diesel'
noms = {c['adresse']: c['nom'] for c in r['cartes'] if c['nom']}
assert noms.get(plants['limiteur'], '').startswith('Limiteur de couple'), noms.get(plants['limiteur'])
assert noms.get(plants['volonte'], '').startswith('Volonté conducteur'), noms.get(plants['volonte'])
assert noms.get(plants['fumee'], '').startswith('Limiteur de fumée'), noms.get(plants['fumee'])
print('EDC16 OK :', r['nb_cartes'], 'cartes,', r['nb_cartes_nommees'], 'nommées')
print(M.resume_fr(r))
# ---- EDC15P synthétique 512 Ko + checksum
d = bytearray(random.getrandbits(8) for _ in range(0x80000))
d[0x40000:0x40010] = b'TSW V2.40 280700'; d[0x40100:0x4010a] = b'0281010812'
# carte 3D EDC15 : ID X (C5xx) + long, axe, ID Y (ECxx) + long, axe, données 19x15
off = 0x52000
blob = le([0xC5A0, 19]) + le(list(range(1000, 4800, 200))) + le([0xEC10, 15]) + le(list(range(0, 6000, 400))) + le([1]*(19*15))
d[off:off+len(blob)] = blob
blocs = [0x10000, 0x14000, 0x4C000, 0x50000, 0x50B80, 0x5C000, 0x60000, 0x60B80, 0x6C000, 0x70000, 0x70B80, 0x7C000]
sa = sb = 0; first = True
for x, y in zip(blocs, blocs[1:]):
    if not first: sa |= 0x8631; sb |= 0xEFCD
    d[y-4:y] = M._tdi41_calc(bytes(d), x, y-4, sa, sb).to_bytes(4, 'little'); first = False
open(T('edc15p_synth.bin'),'wb').write(d)
r = M.analyser(T('edc15p_synth.bin'))
assert r['identite']['famille'].startswith('EDC15'), r['identite']['famille']
assert r['checksum']['statut'] == 'OK', r['checksum']
named = [c for c in r['cartes'] if c['adresse_axe_x'] == off + 4]
assert named and named[0]['nx'] == 19 and named[0]['ny'] == 15, named[:1]
print('EDC15 carte :', named[0]['nom'], '| checksum', r['checksum']['statut'])
d[0x20000] ^= 0xFF
open(T('edc15p_modif.bin'),'wb').write(d)
r2 = M.analyser(T('edc15p_modif.bin'))
assert r2['checksum']['statut'] == 'À CORRIGER', r2['checksum']
print('Checksum après modif :', r2['checksum']['statut'])
# ---- EDC17 synthétique
d = bytearray(b'\xff' * 0x200000)
d[0x100:0x110] = b'EDC17C46/1/2/3 '
off = 0x150000
blob = le([14, 8]) + le(list(range(0, 8192, 600))[:14]) + le(list(range(1000, 9000, 1000))) + le([random.randint(0, 5000) for _ in range(112)])
d[off:off+len(blob)] = blob
open(T('edc17_synth.bin'),'wb').write(d)
r = M.analyser(T('edc17_synth.bin'))
assert r['identite']['famille'].startswith('EDC17') and r['identite']['boutisme'] == 'little'
assert any(c['adresse'] == off + 4 + 28 + 16 for c in r['cartes'])
print('EDC17 OK :', r['identite']['famille'], r['nb_cartes'], 'cartes')
print('TOUS LES TESTS PASSENT')
