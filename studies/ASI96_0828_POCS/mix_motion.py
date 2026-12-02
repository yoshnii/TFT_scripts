"""Plan native POCS round trips on the ASI96 grid, excluding input/positioning time."""
from collections import Counter
import json
import re
from xml.etree import ElementTree as ET
from check_routes import ROOT, regions

def rects(relay):
    return [(int(x),int(y),int(w),int(h)) for y,x,h,w in
            re.findall(r'\((\d+),(\d+)\)\((\d+),(\d+)\)',relay.get('RelayCode'))]

def gap(a,b):
    return max(max(a[i],b[i])-min(a[i]+a[i+2],b[i]+b[i+2]) for i in (0,1))

def plan_cycle(area,cols):
    # Preserve exact active area, prefer the most compact complete rectangle.
    shapes=[(w,h) for h in range(1,15) for w in range(1,15) if w*h==area]
    wells=[r for r in regions['Rec'] if r[0] in {29+18*(c-1) for c in cols}]
    assert len(wells)==16
    for w,h in sorted(shapes,key=lambda s:(abs(s[0]-s[1]),-s[0])):
        dy=(14-h)//2
        states=[]
        for dx in range(15-w):
            rs=[(int(x)+dx,int(y)+dy,w,h) for x,y,_,_ in wells]
            if all(gap(r,hole)>=1 for r in rs for hole in regions['ReagentWell']):
                assert all(gap(a,b)>=3 for i,a in enumerate(rs) for b in rs[i+1:])
                states.append(rs)
        if len(states)>1:
            assert all(b[0][0]==a[0][0]+1 for a,b in zip(states,states[1:]))
            return states+states[-2::-1]
    return None

def run():
    base=ROOT.parents[1]/'projects/POCS_4col_16_10x/PTseq_16_A.elab'
    report={}
    for flow in ET.parse(base).getroot():
        key=flow.get('Name').split()[0]
        if key in ('R09','R14','C17'):continue # embedded incubation sways and final wash
        cmd=next((c for c in flow if c.get('Params')=='SCRIPTCYCLE_TRUE' and '往复混匀' in c.get('Name')) ,None)
        if cmd is None: continue
        native=[r for r in rects(cmd[0]) if 22<=r[0] and r[0]+r[2]<=58 and 27<=r[1]<170]
        areas=Counter(w*h for _,_,w,h in native)
        assert len(areas)==1 and len(native)==16
        area=next(iter(areas))
        result={'electrodes_per_well':area, 'four_col_native_round_s':int(cmd.get('Timeout'))}
        for cols in ((5,8),(1,12)):
            path=plan_cycle(area,cols)
            result[str(cols)]=None if path is None else dict(shape=path[0][0][2:],
                round_s=len(path),ten_rounds_s=len(path)*10,
                frames_row1_xy=[r[0][:2] for r in path])
        report[key]=result
    (ROOT/'常规混匀候选轨迹.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print([(k,v['four_col_native_round_s'],(v['(5, 8)'] or {}).get('round_s')) for k,v in report.items()])

if __name__=='__main__':
    run()
