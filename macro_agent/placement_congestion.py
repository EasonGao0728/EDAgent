"""Verify congestion observations against native routing receipts."""
import hashlib
import re

from .common import read_json, write_json


def routing_congestion(path,rows):
    from .remote_client import placement_routing_logs
    cache=path/'routing-congestion.json'
    data=read_json(cache) if cache.is_file() else {}
    missing={}
    for t in rows:
        saved=data.get(t['slot'],{})
        if saved.get('job_id')!=t['job_id'] or saved.get('def_sha256')!=t['def_sha256']:
            missing[t['slot']]=read_json(path/'postroute'/(t['slot']+'.json'))
    if missing:
        for slot,blob in placement_routing_logs(missing).items():
            raw=missing[slot]
            log=blob.decode(errors='replace')
            wire=int(re.findall(r'#Total wire length = (\d+) um',log)[-1])
            vias=int(re.findall(r'#Total number of vias = (\d+)',log)[-1])
            if 'PLACEMENT_DOWNSTREAM_OK' not in log or (wire,vias)!=(raw['wire_um'],raw['vias']):
                raise ValueError('Native congestion log and routing receipt disagree for '+slot)
            overflow=re.search(r'Overflow after GR:\s*([\d.]+)% H \+ ([\d.]+)% V',log)
            hotspot=re.search(r'\[hotspot\]\s*\|\s*worst\s*\|\s*\((\w+)\)\s*([\d.]+)\s*\|\s*\((\w+)\)\s*([\d.]+)',log)
            if not overflow or not hotspot:
                raise ValueError('Missing global-route congestion report for '+slot)
            data[slot]=dict(job_id=raw['job_id'],def_sha256=raw['def_sha256'],console_sha256=hashlib.sha256(blob).hexdigest(),
                            overflow_h_pct=float(overflow[1]),overflow_v_pct=float(overflow[2]),
                            worst_hotspot_layer=hotspot[1],max_hotspot=float(hotspot[2]),
                            hotspot_total_layer=hotspot[3],max_layer_total_hotspot=float(hotspot[4]),
                            evidence=[overflow[0],hotspot[0]])
        write_json(cache,data)
    return data
