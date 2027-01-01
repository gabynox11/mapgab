"""Définitions libres : la même base pour tout le monde.

Liste des définitions XDF mises en ligne par leurs auteurs sur GitHub et vérifiées pour MapGab. Chaque MapGab les prend lui-même
chez l'auteur (rien n'est recopié dans MapGab : la plupart des auteurs n'ont pas donné de licence), contrôle leur empreinte,
les apprend dans sa base universelle, une seule fois et en arrière-plan. Sans Internet : au prochain démarrage.

N'entre ici qu'une définition essayée sur des cartos d'autres calculateurs sans s'y appliquer à tort."""
import gzip
import hashlib
import json
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "bibliotheque" / "definitions_libres"
ETAT = RACINE / "bibliotheque" / "definitions_libres.json"
MAXI = 20_000_000
_verrou = threading.Lock()

# (dépôt, version figée, licence) : [(nom dans MapGab, chemin chez l'auteur, empreinte SHA-256), …]
SOURCES = {
    ('yuanweize/BMW-XDFs', '7607c1341d463066a29eb3b28fef720f44bbdc19',
     'non précisée'): [
        ('BMW/540iME72_5A01_v2.xdf', 'Me7.2/BMW ME7.2 E39 540i 4.4 V8/XDFS/540iME72_5A01_v2.xdf', 'affd147fb75f05cee68fcdd9173e22499d186393387bfa1303b96a8e2a68467f'),
        ('BMW/5A01.V3.WIP.xdf', 'Me7.2/BMW ME7.2 E39 540i 4.4 V8/XDFS/5A01.V3.WIP.xdf', '320b9e860a125c82588e01016f8253663a15cc0045c7c9d095f52a80b2d8c64b'),
        ('BMW/5A01.Withsmalltables.xdf', 'Me7.2/BMW ME7.2 E39 540i 4.4 V8/XDFS/5A01.Withsmalltables.xdf', 'd667364023d9e245701b1fb4cb8346144d48e900e4e16850f351ab33cc5f3e65'),
        ('BMW/6901.6902.ME72.xdf', 'Me7.2/BMW ME7.2 E39 540i 4.4 V8/XDFS/6901.6902.ME72.xdf', 'b92a78bb5066e42161e3cf3c131912c7d97605fc1b72e623c127ade1416a6d2e'),
        ('BMW/BMW_413_red label_chip623.xdf', 'Misc BMW Xdfs/BMW_413_red label_chip623.xdf', '8a696cc935e90ce4566dfa9b20a6d68abef5f89e4e3a27e8c43f9c2853f317f7'),
        ('BMW/BMW_M20B25_ecu173_sw705.xdf', 'Misc BMW Xdfs/BMW_M20B25_ecu173_sw705.xdf', 'fdfaa74b305f192e8e4058630c8fc4bc684f38b67c2161f9725429f4d9ea2406'),
        ('BMW/E63.xdf', 'ME9/E63/E63.xdf', '92039271e840dc97516c6f5c9380ce0bb246c12968560d6d8ae1589ff1911b49'),
        ('BMW/I8A0S _Standard Units_ - Flex Fuel.xdf', 'MSD80 - N54/FlexFuel/XDFs/I8A0S (Standard Units) - Flex Fuel.xdf', '65dc0c0c69d8acdf02d56f088c442e3e6d95b4ef26996f495bbb42891ed238bd'),
        ('BMW/I8A0S _Standard Units_.xdf', 'MSD80 - N54/I8A0S (Standard Units).xdf', '8c9f70fe96da2624c7671e3e041d84754993079fe4aa61df4f018a21f727fdec'),
        ('BMW/IJE0S _Standard Units_ - Flex Fuel.xdf', 'MSD80 - N54/FlexFuel/XDFs/IJE0S (Standard Units) - Flex Fuel.xdf', '765318464a79af005947d108b83ba8b851e73dae5a77f800aa82508caba62304'),
        ('BMW/IKM0S _Standard Units_ - Flex Fuel.xdf', 'MSD80 - N54/FlexFuel/XDFs/IKM0S (Standard Units) - Flex Fuel.xdf', 'f314bce37df20743a511728fc9200597978a3730d4a8b3ab5cb19d217e671945'),
        ('BMW/INA0S _Standard Units_ - Flex Fuel.xdf', 'MSD80 - N54/FlexFuel/XDFs/INA0S (Standard Units) - Flex Fuel.xdf', 'f81e40880ced6f9a1215590da048934c1f15d759713f492a6cbc204c48176337'),
        ('BMW/M60V8-404DME_public.xdf', 'ME5.2/BMW M5.2 E39 540I/M62 NONTU xdf/M60V8-404DME_public.xdf', '5551c572f8222e5766ea89e9cbb158ce86851b00e757d3d7c9a36514254af25b'),
        ('BMW/MS41_version641.xdf', 'Misc BMW Xdfs/MS41_version641.xdf', '7cd0d0d671abe9cfcbb9d9222ed256f54e864c756a123fe4904f63138820e30d'),
        ('BMW/e46me9.xdf', 'ME9/BMW ME9 VALVETRONIC/e46me9.xdf', '23c66283fabb551f70db0fa9f5adc015c71175704612d97eedb5030630598c9c'),
        ('BMW/mss54hp_64kb_7842981.xdf', 'Misc BMW Xdfs/mss54hp_64kb_7842981.xdf', 'bdfa02096c03f3fa3473a3a12e427ec9bf062859522550ff556724396a02c095'),
        ('BMW/zarboz_98G0B.xdf', 'MSD80 - N54/98G0B.xdf', '1dc5944ac599f6395847895116ef115d0c1c1cf91bde5748f0704ca01ba76363'),
        ('BMW/zarboz_9E60B.xdf', 'MSD80 - N54/9E60B.xdf', '4763d740df5a5bc2fae2ec8bfdcc330a9e952eda7ce4cc538f5ae3c8d6d80dcd'),
        ('BMW/zarboz_MS45.xdf', 'MS45-XDF/MS45.xdf', '0fffdf9664a0c73a65d1c33dee0a0b769f00e1fa6eb8ca3d1b56f59a3a7e4632'),
    ],
    ('th3cavalry/EDC17CP09-Master-XDF-Library', 'b35ada84e53c95b52aedc477238c4bbde89ea4d0',
     'CC BY-SA 4.0'): [
        ('BMW/BMW_EDC17CP09_SW1037397456_E90_N57_v2.5.xdf', 'SW1037397456_E90_N57/BMW_EDC17CP09_SW1037397456_E90_N57_v2.5.xdf', 'bed03e898f20781b029c228500862532dc4322637b27a84657a6f5049db028ac'),
        ('BMW/BMW_EDC17CP09_SW1037397572_F01_N57_v2.5.xdf', 'SW1037397572_F01_N57/BMW_EDC17CP09_SW1037397572_F01_N57_v2.5.xdf', '30b5fb53ae06b2eab158b64a22fa2a29d92836317ee3c9cd2fea6b6e0000b3a4'),
        ('BMW/BMW_EDC17CP09_SW1037399047_E90_M57TU2_v2.5.xdf', 'SW1037399047_E90_M57TU2/BMW_EDC17CP09_SW1037399047_E90_M57TU2_v2.5.xdf', '3494567d56dc21449c85c547c3f7887d7f47946ec2c682c7d533bf48d0825687'),
        ('BMW/BMW_EDC17CP09_SW1037504248_E90_N57_v2.5.xdf', 'SW1037504248_E90_N57/BMW_EDC17CP09_SW1037504248_E90_N57_v2.5.xdf', '51393afd143ca740e898ddf27a24537c1789ca9e943ee4d9086a3eddbdce2012'),
        ('BMW/BMW_EDC17CP09_SW1037504249_E90_N57_v2.5.xdf', 'SW1037504249_E90_N57/BMW_EDC17CP09_SW1037504249_E90_N57_v2.5.xdf', '4f5bca354d0bfc4939abbec077284b4353c6744b293bb13fb763f5e71b1e30d9'),
        ('BMW/BMW_EDC17CP09_SW1037504982_F07_N57_v2.5.xdf', 'SW1037504982_F07_N57/BMW_EDC17CP09_SW1037504982_F07_N57_v2.5.xdf', '542f27c862e50650d7fe01074d3b82e39156722d0b4c18a0cd2cdb275e36a966'),
        ('BMW/BMW_EDC17CP09_SW1037513589_E70_M57TU2_v2.5.xdf', 'SW1037513589_E70_M57TU2/BMW_EDC17CP09_SW1037513589_E70_M57TU2_v2.5.xdf', 'd855091e4a5350f8144390253328b10fc0d5fa47f0f9a13e0c93a51594b1e184'),
        ('BMW/BMW_EDC17CP09_SW1037513590_E70_M57TU2_v2.5.xdf', 'SW1037513590_E70_M57TU2/BMW_EDC17CP09_SW1037513590_E70_M57TU2_v2.5.xdf', 'a4b9598a86b696609b47d6030ffb68dde031dec5928563b1595ede61a5301226'),
        ('BMW/BMW_EDC17CP09_SW1037514074_F07_N57_v2.5.xdf', 'SW1037514074_F07_N57/BMW_EDC17CP09_SW1037514074_F07_N57_v2.5.xdf', '97243ee944697ef8993e57e67b7e29234c5e81dd6b3a73ba2f8d7527984dd219'),
        ('BMW/BMW_EDC17CP09_SW1037516282_E70-E90_M57TU2_v2.5.xdf', 'SW1037516282_E70-E90_M57TU2/BMW_EDC17CP09_SW1037516282_E70-E90_M57TU2_v2.5.xdf', 'e80614ef7cdf7fac8794ffc300511077e8ea278bee16b0eb36aba356c17b5893'),
        ('BMW/BMW_EDC17CP09_SW1037550611_E70_M57TU2_v2.5.xdf', 'SW1037550611_E70_M57TU2/BMW_EDC17CP09_SW1037550611_E70_M57TU2_v2.5.xdf', '8b9c3b72930c0d472d96a311de72b36e8bcd5cabbbf4e6e92e504a3e0cd6dfb9'),
        ('BMW/BMW_EDC17CP09_SW1037550612_E70-E90_M57TU2_v2.5.xdf', 'SW1037550612_E70-E90_M57TU2/BMW_EDC17CP09_SW1037550612_E70-E90_M57TU2_v2.5.xdf', '0434b24a933abe3cca5036971d727c4345f39edafd64b380fffad9ed263cbf32'),
        ('BMW/BMW_EDC17CP09_V8T8_SWFL0000063E_F01_N57OL_EU5_v2.5.xdf', 'V8T8_SWFL0000063E_F01_N57OL_EU5/BMW_EDC17CP09_V8T8_SWFL0000063E_F01_N57OL_EU5_v2.5.xdf', 'f7e5b512b1406ab821b5a478865a6a1971e6dd7e3d8e81cc2aa0f71be48ec7f9'),
        ('BMW/BMW_EDC17CP09_V8T8_SWFL00000640_F01_N57OL_EU3_v2.5.xdf', 'V8T8_SWFL00000640_F01_N57OL_EU3/BMW_EDC17CP09_V8T8_SWFL00000640_F01_N57OL_EU3_v2.5.xdf', 'ac2ec2075bc98763b77baa906f74a68f40454d034728a2f9d42647db7e4e7f81'),
        ('BMW/BMW_EDC17CP09_V8T8_SWFL00000642_F01_N57TL_v2.5.xdf', 'V8T8_SWFL00000642_F01_N57TL/BMW_EDC17CP09_V8T8_SWFL00000642_F01_N57TL_v2.5.xdf', '9a1c40055422ac515f0af8fca506655c6071645981d7481066215efbd5fdc46c'),
        ('BMW/BMW_EDC17CP09_V8T8_SWFL00000738_F07_N57TL_v2.5.xdf', 'V8T8_SWFL00000738_F07_N57TL/BMW_EDC17CP09_V8T8_SWFL00000738_F07_N57TL_v2.5.xdf', '102a65450871ee3ce085ef7bd55571f9b4b6f842f1e5222417fc809fc49dd247'),
        ('BMW/BMW_EDC17CP09_V8T8_SWFL00000BA7_F07_N57OL_EU3_v2.5.xdf', 'V8T8_SWFL00000BA7_F07_N57OL_EU3/BMW_EDC17CP09_V8T8_SWFL00000BA7_F07_N57OL_EU3_v2.5.xdf', 'b93d5c426e0f47802af0856cf22a1c61876323c10410d23a79e3abfc9b0bec9d'),
    ],
    ('sostisoft/ecu-definitions', 'd5899b85e7b97e15b46990d574c44e9dbb525885',
     'non précisée'): [
        ('BMW/Bosch_ME7.2_BMW_V8_05A0_512KB.xdf', 'BMW/ME7.2_M62TU_V8/Bosch_ME7.2_BMW_V8_05A0_512KB.xdf', 'b0cbd20e24cdc773a5220db9f53c91e8620e2ecb080484ba5d5e30b96916938e'),
        ('BMW/Bosch_ME7.2_BMW_V8_05A0_64KB.xdf', 'BMW/ME7.2_M62TU_V8/Bosch_ME7.2_BMW_V8_05A0_64KB.xdf', '7644cb949c436cdbad0f161c18c49b5daac114b5b51fa069082f909bf0622c93'),
        ('BMW/Bosch_ME7.2_BMW_V8_0650_512KB.xdf', 'BMW/ME7.2_M62TU_V8/Bosch_ME7.2_BMW_V8_0650_512KB.xdf', '1bbd038847f9f8db3b1ca5477ab0d6dd4c1943364497826f857036c24d5d7787'),
        ('BMW/Bosch_ME7.2_BMW_V8_0650_64KB.xdf', 'BMW/ME7.2_M62TU_V8/Bosch_ME7.2_BMW_V8_0650_64KB.xdf', '5cd3a9d5ed01340f55ca1fa305d7a0ea35df67150e6c7c229b3d5c0537b2a787'),
        ('BMW/I8A0S Custom.xdf', 'BMW/N54_MSD80/I8A0S Custom.xdf', '23424d55893e2126176db97fbaf221fb98c51527849ed0ca5c78dc16aa12f1fe'),
        ('BMW/I8A0S Legacy Custom.xdf', 'BMW/N54_MSD80/I8A0S Legacy Custom.xdf', '58a762bf055948134b79a9ce89ae7346439c01fe1b62dccfe8a604936a7be1be'),
        ('BMW/S58_M3_M4_00005C64143206.xdf', 'BMW/S58_M3_M4/00005C64143206.xdf', '3f559875663946f67897c2994d5718ca8486515f57b9d4ee69b2dca4c1bf0f25'),
        ('BMW/S58_M3_M4_00005C64144606.xdf', 'BMW/S58_M3_M4/00005C64144606.xdf', 'c75bf835d6d893307b95ebeae83412db489eeacd6fa317ab8bca432a4c2ac8aa'),
        ('BMW/Siemens_GS20_G10C9000_7552700_64K.xdf', 'BMW/GS20_TCU/Siemens_GS20_G10C9000_7552700_64K.xdf', '1579758e8f242d68aac75017a927df12ee2face9bfcac61b317b60f99673d42a'),
        ('BMW/Siemens_MS42_0110C6_Community_Patchlist_v1.6.1.xdf', 'BMW/MS42_M52TU/Siemens_MS42_0110C6_Community_Patchlist_v1.6.1.xdf', 'c66e3e54f35e852219c7701991de43642f1bee2d5ca6269c8107772d22711d93'),
        ('BMW/Siemens_MS42_0110C6_Community_Patchlist_v1.7.1.xdf', 'BMW/MS42_M52TU/Siemens_MS42_0110C6_Community_Patchlist_v1.7.1.xdf', '7584841396c06c8716e48cbb411e18c3b632dfee5394d2c63558e566b92387fd'),
        ('BMW/Siemens_MS43_MS430069_Community_Patchlist.xdf', 'BMW/MS43_M54/Siemens_MS43_MS430069_Community_Patchlist.xdf', 'c55c25dcb66cd19977d225a3c23c3ece57a7d1e67426bcc50da7e5865e1240f9'),
        ('BMW/Siemens_MS43_MS430069_Community_Patchlist_v2.5.xdf', 'BMW/MS43_M54/Siemens_MS43_MS430069_Community_Patchlist_v2.5.xdf', 'a36374e88c0cf090bd39216a96e00a4896320e2bbe4f8935dbf56897ec311137'),
        ('BMW/Siemens_MS43_MS430069_Community_Patchlist_v2.9.1.xdf', 'BMW/MS43_M54/Siemens_MS43_MS430069_Community_Patchlist_v2.9.1.xdf', '7d5788140991d160a238ff8a0936615da23af7328171c00d9ad63f5f9626571f'),
        ('BMW/Siemens_MS43_MS430069_Community_Patchlist_v2.9.2.xdf', 'BMW/MS43_M54/Siemens_MS43_MS430069_Community_Patchlist_v2.9.2.xdf', 'ac7349125756548708c03327dc11ce920b93905a252374f25b78ebd054e6eadd'),
        ('BMW/Siemens_SMG_II_510_512K.xdf', 'BMW/E46_M3_SMG_II/Siemens_SMG_II_510_512K.xdf', '18ab4e1acc7bec77f737ada557e21925d4a8db174d110abad2e35f559358218d'),
        ('Volvo/M44_B6304_S90_0002.xdf', 'Volvo/960_V90_S90_M44/M44_B6304_S90_0002.xdf', 'cf781fd9f23a024a83c2be53ff46a43bfa8b53a057b6d12c0099e12a64c1a768'),
    ],
    ('kmalinich/BMW-6HPxx-XDF', '3ec34c3d48f4fd1706ad24842b41219c485cecd9',
     'non précisée'): [
        ('BMW/ZF-6HP.xdf', 'ZF-6HP.xdf', '34c25370794eb8e6f841c14210dc41ad67ff5c973c579dcf6e80c603cb13f52e'),
    ],
    ('amemya/me75-toolkit', '4cb3fbcd07a717257fb62e6867c8cd55c2fd9162',
     'non précisée'): [
        ('VAG/06A906032ES_aligned.xdf', 'xdf/06A906032ES_aligned.xdf', '3614523383bd02f6fed00768608d162f8396a4378fe8390e8565708aaa959104'),
        ('VAG/06A906032HJ_EN_aligned.xdf', 'xdf/06A906032HJ_EN_aligned.xdf', '74c8ad57e72ae014365878c79d146e77d99d5745b66392fb5eb43c3b5d6319ec'),
        ('VAG/06A906032HN.xdf', 'data/06A906032HN.xdf', '0fe351b65474d313be38feeb335d89ee2a2dc4b3f909a453699542a7b80255a2'),
        ('VAG/06A906032LP_aligned.xdf', 'xdf/06A906032LP_aligned.xdf', '0354a9e53bfbd48b6fd2e3e3d0ad3652cfe63d081fadffc52701f319a4a1a560'),
    ],
    ('kforth/Volvo-ME7-BINs', '37ca318b579a3e0be6c28986ad31f7039a70f82f',
     'MIT'): [
        ('VAG/8E0909518AL_0005_386802_5120mbar 2020_05_10.xdf', 'assets/defs/TunerPro/8E0909518AL_0005_386802_5120mbar 2020_05_10.xdf', '627caccec1bdc0ab45444038621af66ecca5a93898fc68a4fa20191dc6bf48e2'),
        ('Volvo/20FWHJ.xdf', 'assets/defs/TunerPro/more/20FWHJ.xdf', '4171441653fa06060a4d96aa34a7699f2725ee2ef62798e837d8a09ba1fc70f9'),
        ('Volvo/20NGHJ.xdf', 'assets/defs/TunerPro/more/20NGHJ.xdf', '5d0c48f5a652a534a8ff7728ed8791ce4e6375f0efc3c7278ed2a3c4ee59c4e2'),
        ('Volvo/40LNHJ 2.xdf', 'assets/defs/TunerPro/40LNHJ 2.xdf', '2574e7259f05b8313126f6717d808e7bd38411e9fc0a52da190861a48b9e1d94'),
        ('Volvo/40LNHJ.xdf', 'assets/defs/TunerPro/40LNHJ.xdf', '7565129ad77bd06d7253abf774690b185761b7e6f43994daae057a3d88b5e9de'),
        ('Volvo/50GMHJ.xdf', 'assets/defs/TunerPro/50GMHJ.xdf', '9691147025d44b460690290943738db3192a6b137c9ec2f85fdf14302ac01ffd'),
        ('Volvo/50GSHJ 4.xdf', 'assets/defs/TunerPro/more/50GSHJ 4.xdf', 'da52534392e72a14347e2ee9dd0cf81f7ea274c42ead03d553b058b7b8efbe97'),
        ('Volvo/50GSHJ.xdf', 'assets/defs/TunerPro/more/50GSHJ.xdf', '90a48db4f182d204d0246f3c42549aababe5555c3c5482bcd301c38ecae5deec'),
        ('Volvo/50JPHJ.xdf', 'assets/defs/TunerPro/more/50JPHJ.xdf', '48ab447894b522bb85b116c56368ed06719fc1cbc0c36d431447aaafdd8ee230'),
        ('Volvo/50QKHJ 2.xdf', 'assets/defs/TunerPro/more/50QKHJ 2.xdf', '6f2bc134b5c31d9db2eea3e3c073bdf34d0d1025323b3674dfc779a49b31b379'),
        ('Volvo/50QKHJ.xdf', 'assets/defs/TunerPro/more/50QKHJ.xdf', '0c6e38b12f5a8f4ec12342ffe592dc5f8e3cd31295abc899273f0772f5c75d5c'),
        ('Volvo/50WRHJ 3.xdf', 'assets/defs/TunerPro/more/50WRHJ 3.xdf', 'c85c711c48a93644edfb70911457664f199312776da992697ae145b209a4af13'),
        ('Volvo/50WRHJ 6.xdf', 'assets/defs/TunerPro/more/50WRHJ 6.xdf', '862b7d8eac0a186cf76dfefee031c079e36ceed9b1bf2fd64fe6303da0055389'),
        ('Volvo/50WRHJ 7.xdf', 'assets/defs/TunerPro/more/50WRHJ 7.xdf', 'a8de7832d47ea0d9548daa129d53709d4f3ff97e48cb4541d78e789142392421'),
        ('Volvo/50WRHJ.xdf', 'assets/defs/TunerPro/50WRHJ.xdf', 'f5b28d8efcc99ac11eb447f4dbbd32196169a5019448802b8208e8761c07e1ec'),
        ('Volvo/more_50GMHJ.xdf', 'assets/defs/TunerPro/more/50GMHJ.xdf', 'e5c8addd55e332f2d481810f79b261abf79a2b3cdf317f4e3c0b94dee29eed6f'),
    ],
}


def _etat():
    try:
        return set(json.loads(ETAT.read_text(encoding="utf-8"))["faits"])
    except Exception:  # noqa
        return set()


def _sauver(faits):
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    t = ETAT.with_suffix(".tmp")
    t.write_text(json.dumps({"faits": sorted(faits)}), encoding="utf-8")
    t.replace(ETAT)


def _prendre(depot, version, chemin, empreinte):
    """Le fichier chez son auteur. Refusé s'il n'est pas exactement celui qui a été vérifié."""
    req = urllib.request.Request(f"https://raw.githubusercontent.com/{depot}/{version}/{urllib.parse.quote(chemin)}",
                                 headers={"User-Agent": "MapGab", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        b = r.read(MAXI + 1)
        if r.headers.get("Content-Encoding") == "gzip":
            b = gzip.decompress(b)
    if len(b) > MAXI or hashlib.sha256(b).hexdigest() != empreinte:
        raise ValueError("fichier différent de celui qui a été vérifié")
    return b


def completer(log=print):
    """Apprend ce qui manque. -> nombre de définitions ajoutées."""
    from . import MOBILE, biblio, universel as U
    if MOBILE or not U.disponible():
        return 0
    with _verrou:
        faits = _etat()
        reste = [(d, v, *x) for (d, v, _), l in SOURCES.items() for x in l if x[2] not in faits]
        if not reste:
            return 0
        cx = U._cx()
        connus = {str(f).replace("\\", "/").rsplit("/", 1)[-1] for (f,) in cx.execute("SELECT fichier FROM calibrations")}
        cx.close()
        log(f"Définitions libres : {len(reste)} à vérifier, en arrière-plan…")
        n = echecs = 0
        for depot, version, local, chemin, empreinte in reste:
            while biblio.PAUSE.is_set():                      # tu travailles sur une carto : on attend
                time.sleep(5)
            if local.rsplit("/", 1)[-1] not in connus:
                try:
                    b = _prendre(depot, version, chemin, empreinte)
                except Exception:  # noqa — pas d'Internet, fichier retiré… : réessayé au prochain démarrage
                    echecs += 1
                    if echecs >= 3 and not n:
                        break
                    continue
                f = DOSSIER / local
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b)
                rate = []
                k = U.apprendre_definition(f, lambda t: rate.append(t) if "non importé" in t else None)
                f.unlink(missing_ok=True)                     # appris : le fichier ne sert plus
                if rate:
                    echecs += 1
                    continue
                n += k
            faits.add(empreinte)
            _sauver(faits)
            time.sleep(0.05)
        if n:
            log(f"Définitions libres : {n} logiciel(s) de plus dans la base universelle")
        if echecs:
            log(f"Définitions libres : {echecs} non prise(s) pour l'instant, nouvel essai au prochain démarrage")
        return n
