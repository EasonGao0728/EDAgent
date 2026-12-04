"""Adapt the two registered Sky130 cell masters to the existing pin-HPWL reader."""
import hashlib
from pathlib import Path
import re
import tempfile

from .def_validation import read_def
from .pin_metrics import measure
from .placement_policy import CASE


LEFS = {'sky130_fd_sc_hs_merged.lef': 'bcf8e2f0c90417b4002d2b96b348e63c806d69f6d44b9a465e0c830215b67a5a',
        'sky130_sram_1rw1r_44x64_8.lef': 'd7b002a00fb84d9b141740265e58daa9f2b235763585b104746fc9230c4de706'}


def used_lef(masters):
    root = Path(__file__).resolve().parents[1]/'cases'/CASE/'pdk/lef'
    sections = {}
    for name, expected in LEFS.items():
        raw = (root/name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError('Unqualified Sky130 LEF ' + name)
        for match in re.finditer(r'^MACRO (\S+)\s*$(.*?)^END \1\s*$', raw.decode().replace('\r\n','\n'),
                                 re.M | re.S):
            if match[1] in masters:
                if match[1] in sections:
                    raise ValueError('Duplicate used LEF master')
                # Only normalize whitespace around the two unchanged SIZE tokens.
                sections[match[1]] = re.sub(r'\bSIZE\s+([\d.]+)\s+BY\s+([\d.]+)', r'SIZE \1 BY \2', match[0])
    if sections.keys() != masters:
        raise ValueError('Missing used LEF master')
    return '\n'.join(sections.values())


def audit(path, trial, receipt):
    from .remote_client import placement_artifacts
    folder = path/'artifacts'/trial['slot']
    placement_artifacts(folder, receipt)
    placed = folder/'iPL_result.def'
    masters = {cell['master'] for cell in read_def(placed)['components'].values()}
    with tempfile.TemporaryDirectory() as scratch:
        adapted = Path(scratch)/'used-masters.lef'
        adapted.write_bytes(used_lef(masters).encode())
        measured = measure(placed, [adapted])
    return {'hpwl_dbu': measured['hpwl_dbu'], 'io_net_hpwl_dbu': measured['io_net_hpwl_dbu'],
            'units': measured['units'], 'nets': measured['nets'], 'instances': measured['instances'],
            'definition': measured['definition'], 'version': measured['schema_version'], 'input_lefs': LEFS,
            'def_sha256': measured['sources'][0]['sha256'], 'normalized_lef_sha256': measured['sources'][1]['sha256'],
            'reader_sha256': hashlib.sha256(Path(__file__).with_name('pin_metrics.py').read_bytes()).hexdigest(),
            'adapter_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
