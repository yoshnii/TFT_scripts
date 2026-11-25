"""Replay a single column on four-column geometry with the real four F collectors."""
from pathlib import Path
import inspect
import sys,json
from xml.etree import ElementTree as ET
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'generator'))
from wide_quarters import install
import fixed_waste_collect as fixed, transport_spacing as spacing
from project_structure import prepare_scripts
from update_parallel_local import register
from update_transport_cleanup_local import seed,last_hv
from update_refill_local import FrameTrace
from update_ready_parallel_local import check_dwell
from six_column_schedule import waste,frames
from outlet import band
from update_six_column_local import PROJECT,SCRIPT
case=sys.argv[1]
ids=(2013,51000) if case=='R05' else (4013,51002)
volume=5 if case=='R05' else 6.16
variant=sys.argv[2] if len(sys.argv)>2 else 'wide'
if variant=='wide':
    install(True)
    old_channel=spacing.in_channel
    def in_channel(s,r):
        if r[2]!=8:return old_channel(s,r)
        gx=getattr(s,'batch_channel_x',None)
        return gx is not None and gx-14<=r[0] and r[0]+8<=gx+8 and r[1]>=23 and r[1]+r[3]<=171
    spacing.in_channel=in_channel
    old_job=fixed.make_job
    def make_job(s,spec,blobs):
        j=old_job(s,spec,blobs)
        assert j['expected']==16
        j['expected']=8
        return j
    fixed.make_job=make_job

elif variant=='width_only':
    from wide_quarters import geometry
    geometry()
elif variant=='cut':
    import wide_r05,captured_channels,native_packets
    def shorter(scene,*args,**kwargs):
        kwargs['frame_ms']=[1000]*len(kwargs['frame_ms'])
        return native_packets.partition(scene,*args,**kwargs)
    wide_r05.partition=captured_channels.partition=shorter
elif variant=='gap':
    original=spacing.required
    def corridor(scene,a,ra,b,rb):
        v=original(scene,a,ra,b,rb)
        gx=getattr(scene,'batch_channel_x',None)
        if (gx is not None and ra[0]==rb[0]==gx and min(ra[1],rb[1])>=23
                and max(ra[1]+ra[3],rb[1]+rb[3])<=171
                and all(getattr(d,'continuous_waste_exit',False) for d in (a,b))):
            return min(v,5)
        return v
    spacing.required=corridor
elif variant=='refill':
    import wide_r05,captured_channels
    for mod,fn in [(wide_r05,'_first_half'),(captured_channels,'quarter')]:
        source=inspect.getsource(getattr(mod,fn))
        wait="W._drain(S,lambda:all(S.drops.get(d.name) is not d or d.rect[0]>=gx for d in tiles))"
        assert source.count(wait)==1
        exec(source.replace(wait,'if index % 2: '+wait),mod.__dict__)
elif variant!='base':raise ValueError(variant)
flows=list(ET.parse(PROJECT/SCRIPT).getroot())
by_id={int(f.get('ID')):f for f in flows}
p=seed(last_hv(flows[flows.index(by_id[ids[0]])-1]),[('',volume)])
if case=='C05':p.S.flush()
p.magnet_state='up'
trace=FrameTrace(p)
p.supernatant_off('R1' if case=='R05' else 'C',by_id[ids[0]].get('Name').split(' · ')[0])
check_dwell(p,trace)
ads=[e for e in p.S.fixed_waste_events if e['kind']=='absorb']
per_row=4 if variant=='wide' else 8
assert len(ads)==16*per_row and all(abs(e['packet_ul']-volume/per_row)<1e-8 for e in ads)
assert len(p.S.manual_aspirations)==2
for _,a in p.S.manual_aspirations:
    assert a['hole_overlap_recovery'] and set(a['port_volumes'])=={'F1','F2','F3','F4'}
    assert all(abs(v-2*volume)<1e-8 for v in a['port_volumes'].values())
out=[register(f,i,by_id) for f,i in zip(prepare_scripts(p.segs,'ChipArea_192_256_96_SIRO',1)[0][0].flows,ids,strict=True)]
# The two phases include the native F port withdrawal and operator handoff.
n=waste(*out)
if variant=='base':
    for f,i in zip(out,ids,strict=True):assert frames(f[0])==frames(by_id[i][0])

print(json.dumps(dict(case=case,variant=variant,bottom_band_s=[band(f) for f in out],seconds=[int(f.get('Timeout')) for f in out],overlap=n,packets=len(ads),ul_per_stop=volume*8)))
