"""Replay G14 using the complete native section with the downstream electrode handoff."""
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'generator'))
from update_six_column_local import PROJECT as MAIN, SCRIPT
import geom,ops,top_horizontal as top
from update_transport_cleanup_local import seed
from update_parallel_local import register
from project_structure import prepare_scripts
from waste_recovery import boxes
from wide_quarters import geometry
mode=sys.argv[1]
assert mode in ('base','wide','width_only','six_outer')
wide=mode in ('wide','six_outer')
if mode in ('width_only','wide'):geometry()
if wide:
    original=geom.gap_x
    geom.gap_x=lambda k:5 if k==0 else original(k)
    top.PLANS['G14']=(4,8,1.25,200,{200:(20,10),100:(20,5),50:(10,5)},(5,5),2)
old={int(f.get('ID')):f for f in ET.parse(MAIN/SCRIPT).getroot()}
plan=seed(old[2000][0][0],[('',2.5)])
plan.add_reagent('R1','R02 trial','G14',2.5)
flows=prepare_scripts(plan.segs,'ChipArea_192_256_96_SIRO',1)[0][0].flows
flow=register(flows[-1],50002,old)
live=old[50002]
if not wide:
    fields=('RelayCode','Duration','Amp','WaveForm','Freq')
    def frames(f):return [tuple(r.get(k) for k in fields) for r in f.iter('RelayItem')]
    assert frames(flow)==frames(live)
targets=sorted(boxes(live[-1][-1].get('RelayCode','')),key=lambda b:b[1])
assert all(d.vol==5 for d in plan.S.drops.values()) and len(plan.S.drops)==16
for row in range(1,17):
    assert sum(e['actual_ul'] for e in plan.S.native_leaf_events if e['row']==row)==2.5
ops.move_rects(plan.S,{ln.name:rc[0] for ln,rc in zip(plan.ALL,targets)})
assert sorted(d.rect for d in plan.S.drops.values())==sorted(targets)
extra=sum(r.dur for r in plan.S.relays)//1000
print(json.dumps(dict(variant=mode,wide=wide,seconds=int(flow.get('Timeout'))+extra,handoff_seconds=extra,
                      packets=len(plan.S.native_leaf_events),sources=4)))
