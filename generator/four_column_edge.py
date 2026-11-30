"""Four-column outlet variant. Replay native row splitting, then drain by row parity."""
from collections import Counter, defaultdict
from copy import deepcopy
import csv
import hashlib
import io
import json
from xml.etree import ElementTree as ET

from build_four_column import DEST, SCRIPT, board
from continuous_sections import refresh_tables
from dual_outlet import xml, replace_flow, retime
from loading_sections import OVERLAP, SUCTION_TABLE, PAGE, json_bytes
from six_column_schedule import frames, seconds, write_frames
from update_waste_inlet_local import check_footprints
from scene import _gap
import geom

# Number of native preparation commands, packets per row, actual uL per packet.
CASES = {'A06': (2, 2, .75), 'B07': (3, 1, .6),
         'R05': (1, 4, .625), 'R06': (1, 4, .625),
         'C05': (1, 4, .77), 'C06': (1, 4, .77),
         'R19': (1, 4, .75), 'C15': (1, 4, .75), 'C18': (1, 4, .75)}
EDGE = 192
LEFT, RIGHT = 7, 68


def template(stage, states):
    """Trace each outgoing rigid packet back from row one's exit to its last well frame."""
    masked = [set(r for r in rects if 27 <= r[1] < 33 and r[0] >= 18)
              for _, rects in states]
    launches = {}
    shape = (3, 4) if stage == 'B07' else (4, 4)
    for t in range(1, len(states)):
        for x,y,w,h in states[t][1] - states[t-1][1]:
            if y != 33 or x < 58 or (w,h) != shape or (x,32,w,h) not in states[t-1][1]:
                continue
            rect = (x,32,w,h)
            i = t-1
            while rect[0] >= 58:
                masked[i].remove(rect)
                px,py,pw,ph = rect
                candidates = {(px-1,py,pw,ph), (px,py-1,pw,ph), rect} & states[i-1][1]
                assert len(candidates) == 1, (stage,i,rect,candidates)
                rect, = candidates
                i -= 1
            assert rect[0] == 57
            launches[i+1] = (58,rect[1],pw,ph)
    assert len(launches) == CASES[stage][1], (stage, launches)
    if stage in ('A06','B07'):
        for i,mask in enumerate(masked):
            masked[i] = {r for r in mask if r[0]>=22 and not
                         (stage=='A06' and r[2:] in ((4,5),(8,5)))}
    end = max(max(launches),max(i for i in range(1,len(masked)) if masked[i] != masked[i-1]))
    return masked[:end+6], launches


def mirror(rect, axis):
    x,y,w,h = rect
    return axis-x-w,y,w,h


def column(rects, axis):
    return frozenset((xx,y+row*9,w,h) for row in range(16)
                     for rect in rects for xx,y,w,h in
                     [(mirror(rect,axis) if row%2 else rect)])


def align(rect, axis, reverse=False):
    """Translate even-row residents between their native and reflected positions."""
    x,y,w,h = rect
    end = mirror(rect,axis)[0]
    start,stop = (end,x) if reverse else (x,end)
    direction = 1 if start<stop else -1
    out = []
    for i,xx in enumerate(range(start,stop+direction,direction)):
        state = frozenset((xx if j%2 else x,y+9*j,w,h) for j in range(16))
        out.append(state)
        if w*h>30 and i and i%2==0:
            out.extend([state]*2)
    return out


def wave(rect,axis):
    routes=[]
    for row in range(16):
        x,y,w,h = mirror(rect,axis) if row%2 else rect
        y += row*9
        rail = LEFT if row%2 else RIGHT
        dx = 1 if x<rail else -1
        path = [(xx,y,w,h) for xx in range(x,rail,dx)]
        path += [(rail,yy,w,h) for yy in range(y,EDGE-h+1)]
        assert path and path[-1][1]+h==EDGE
        routes.append(path)
    return [frozenset(p[i] for p in routes if i<len(p)) for i in range(max(map(len,routes)))],routes


def clear(a,b,gap=6):
    return all(_gap(x,y)>=gap for x in a for y in b)


def plan(stage,states,boundaries):
    axis = 83 if stage=='B07' else 80
    masks, launches = template(stage, states)
    setting = states[0][0]
    assert all(s==setting for s,rs in states)
    history=[]
    moving=defaultdict(set)
    receipts=[]
    old_to_new={}
    if stage not in ('R06','C06','B07'):
        initial, = masks[0]
        history += align(initial,axis)[:-1]
    if stage=='B07':
        # The host is positioned before loading. Dispense within one cell of the
        # same B-hole. Slide the even-row reagent four cells towards its split.
        host,liquid=sorted(masks[0])
        for x in range(39,mirror(liquid,axis)[0]-1,-1):
            mask=set(column({host},axis))
            mask.update(((x if j%2 else liquid[0]),liquid[1]+9*j,*liquid[2:]) for j in range(16))
            history.append(frozenset(mask))
    for t,mask in enumerate(masks):
        source=column(mask,axis)
        if t in launches:
            chunk,routes=wave(launches[t],axis)
            start=len(history)
            while any(not clear(group, moving.get(start+i,())) for i,group in enumerate(chunk)):
                start+=1
            history.extend([history[-1]]*(start-len(history)))
            for i,group in enumerate(chunk):
                moving[start+i].update(group)
            for j,path in enumerate(routes):
                receipts.append((j+1,start,len(path),path[-1]))
        old_to_new[t]=len(history)
        # Former F-receiver queues can leave the entire local well motionless
        # for minutes. All specified separation dwells here are <= 5 seconds.
        # Retain 12 seconds around each identical local mask and every boundary.
        if t not in launches and t not in boundaries and t>12 and all(
                masks[i]==mask and i not in launches for i in range(t-12,t)):
            continue
        history.append(source)
    if stage in ('A06','B07'):
        resident,=masks[-1]
        history.extend(align(resident,axis,True)[1:])
    if stage in ('R05','C05'):
        # The native continuation in the next section starts one step farther apart.
        assert len(masks[-1])==3
    while len(history)<=max(moving)+1:
        history.append(history[-1])
    for t,group in moving.items():
        held=history[t]
        assert clear(group,held,geom.MIN_GAP),(stage,t,'overlap',group & held)
        for a in group:
            assert all(_gap(a,b)>=6 for b in group if a!=b),(stage,t,a)
        history[t]=held | group
    for row,start,duration,last in receipts:
        assert last in history[start+duration-1] and last not in history[start+duration]
        assert last[0] == (RIGHT if row%2 else LEFT)
    assert Counter(r[0] for r in receipts)=={r:CASES[stage][1] for r in range(1,17)}
    assert sum(len(v) for v in moving.values())==sum(d for _,_,d,_ in receipts)
    for rect in set().union(*history):
        assert not geom.between_lanes(rect) and geom.reaction_holes_ok(rect), (stage,rect)
    if stage in ('A06','B07'):
        # Keep native inlet trajectory and timing. Find its earliest compatible
        # start at or after the native first movement, checking the entire window.
        guest=[]
        for _,rs in states:
            guest.append(frozenset(r for r in rs if r[1]<27 or
                         (r[0]<22 and r[1]<168) or
                         (stage=='A06' and r[2:] in ((4,5),(8,5)) and 27<=r[1]<168 and r[0]<58)))
        offset=0
        original_end=history[-1]
        # In-well approaches are native and follow the completed resident handoff.
        def compatible(t,g):
            if t>=len(history):return True
            if history[t]==original_end and t>max(moving):return True
            return clear(history[t],g)
        while any(not compatible(t+offset,g) for t,g in enumerate(guest)):
            offset+=1
            assert offset<=len(history)
        assert all(clear(h,guest[0]) for h in history[:offset])
        length=max(len(history),offset+len(guest))
        history=[history[min(t,len(history)-1)] | guest[max(0,min(len(guest)-1,t-offset))]
                 for t in range(length)]
        assert history[-1]==states[-1][1],(stage,'handoff',history[-1]^states[-1][1])
    divisions=[old_to_new[t] for t in boundaries]
    if stage=='B07':divisions[0]=1  # operator loads on this single held frame
    return [(setting,r) for r in history],divisions,receipts


def update(data, overview_name):
    """Apply only after the continuous-section four-column build."""
    board.configure()
    original = data[SCRIPT].decode()
    root=ET.fromstring(original)
    before=retime(root)
    layout=ET.fromstring(data[SCRIPT+'.layout'])
    overview=json.loads(data[overview_name])
    assert before==overview['full_s'] and 'bottom_edge' not in overview
    text=original
    stats={}
    for flow in root:
        key=flow.get('Name').split()[0]
        if key not in CASES:
            continue
        count,per_row,volume=CASES[key]
        duration=seconds(flow)
        commands=list(flow)[:count]
        assert max(int(r.get('Duration')) for cmd in commands for r in cmd)<=5000
        native=[state for cmd in commands for state in frames(cmd)]
        boundaries=[sum(seconds(c) for c in commands[:i]) for i in range(1,count)]
        track,limits,arrivals=plan(key,native,boundaries)
        ui=layout.find("Flow[@ID='%s']" % flow.get('ID'))
        if key=='B07':
            prep=deepcopy(commands[0])
            prep.set('ID','79531')
            assert original.count('ID="79531"')==0
            prep.set('Name','偶数行样本定位，留出左侧排废通道')
            setting=native[0][0]
            write_frames(prep,[(setting,rs) for rs in align((27,28,8,5),83)])
            flow.insert(0,prep)
            commands[0].set('PreTask','79531,FS')
            item=deepcopy(ui[0])
            item.set('ID','79531')
            ui.insert(0,item)
            for j,node in enumerate(ui):
                node.set('Position',f'0,{30*j}')
        for cmd,start,end in zip(commands,[0]+limits,limits+[len(track)],strict=True):
            write_frames(cmd,track[start:end])
        base=flow.get('Name').split(' · F')[0].replace('、孔旁收尾后撤电','')
        flow.set('Name',base+' · 双侧直下至片底撤电')
        description={'A06':'cDNA余液','B07':'接头余液','C18':'清洗废液',
                     'R19':'携珠清理液','C15':'携珠清理液'}.get(key,'磁铁保持升起，分离水相')
        commands[-1].set('Name',description+' · 奇数行向右、偶数行向左，各滴到片底撤电')
        delta=len(track)-len(native)+(seconds(prep) if key=='B07' else 0)
        flow.set('Timeout',str(duration+delta))
        ui.set('Name',flow.get('Name'))
        for a,b in zip(flow,ui,strict=True):
            assert a.get('ID')==b.get('ID')
            b.set('Name',a.get('Name'))
        check_footprints(flow)
        text=replace_flow(text,flow.get('ID'),xml(flow))
        stats[key]=dict(before_s=duration,after_s=seconds(flow),packets=len(arrivals),
                        total_ul=round(len(arrivals)*volume,5),
                        left_packets=per_row*8,right_packets=per_row*8)
        overview['stages'][key]['four']=seconds(flow)
    assert stats.keys()==CASES.keys()
    total=retime(ET.fromstring(text))
    assert total-before==sum(s['after_s']-s['before_s'] for s in stats.values())
    # Cross-check the native output itself, independently of the receipt list.
    for f in ET.fromstring(text):
        k=f.get('Name').split()[0]
        if k not in stats:
            old=ET.fromstring(original).find("Flow[@ID='%s']"%f.get('ID'))
            assert ET.tostring(f)==ET.tostring(old)
            continue
        n=CASES[k][0]+(k=='B07')
        native=[rs for c in list(f)[:n] for _,rs in frames(c)]
        ends=Counter()
        for a,b in zip(native,native[1:]):
            for x,y,w,h in a-b:
                if y+h==EDGE:
                    assert (x,y-1,w,h) not in b and x in (LEFT,RIGHT)
                    ends[x]+=1
            for x,y,w,h in b-a:
                if y>=168:
                    assert x in (LEFT,RIGHT) and (x,y-1,w,h) in a,(k,x,y)
        assert ends=={LEFT:stats[k]['left_packets'],RIGHT:stats[k]['right_packets']}
    data[SCRIPT]=text.encode()
    data[SCRIPT+'.layout']=ET.tostring(layout,encoding='utf-8',xml_declaration=True)
    main=ET.fromstring(data['main.elab'])
    assert seconds(main[0])==before
    main[0].set('Timeout',str(total))
    data['main.elab']=ET.tostring(main,encoding='utf-8',xml_declaration=True)
    rows=list(csv.reader(io.StringIO(data[SUCTION_TABLE].decode('utf-8-sig'))))
    f_rows=[r for r in rows[1:] if r[5].startswith('F')]
    assert len(f_rows)==len(CASES)
    for r in f_rows:
        assert abs(float(r[6])-stats[r[2].split()[0]]['total_ul'])<1e-7
    kept=[rows[0]]+[r for r in rows[1:] if r not in f_rows]
    assert len(kept)==5 and all(r[5].startswith('S') for r in kept[1:])
    out=io.StringIO(newline='')
    csv.writer(out).writerows(kept)
    data[SUCTION_TABLE]=out.getvalue().encode('utf-8-sig')
    refresh_tables(data,list(root))
    note='本工程按理想底边排液计时。奇数行向右、偶数行向左，废液前缘到达第192行电极后撤电。实物需要底边接收废液，本版本尚未上片验证。'
    data[PAGE]=data[PAGE].decode().replace('<h2>手工加液','<p>'+note+'</p><h2>手工加液',1).encode()
    report=dict(before_s=before,after_s=total,sections=stats,edge_y=191,
                left_x=LEFT,right_x=RIGHT,wet_run=False)
    # Keep previous published trial measurements explicitly tied to their source.
    historic_names=('overlap_s','additional_well_exit_overlap_s','route_checks','dual_outlet',
                    'cleanup_row_outlet','aliquot_row_outlet','local_inlet_wait')
    overview['prior_fixed_port_measurements']={k:overview.pop(k) for k in historic_names if k in overview}
    overview.update(bottom_edge=report,full_s=total)
    overview['checks']['native_relay_frames']=sum(1 for _ in root.iter('RelayItem'))
    overview['through_recovery_s']=sum(seconds(f)*int(f.get('Repeats')) for f in list(root)[:next(
        i for i,f in enumerate(root,1) if f.get('Name').startswith('C12 '))])
    data[overview_name]=json_bytes(overview)
    detail=json.loads(data[OVERLAP])
    detail['prior_fixed_port_timing']={k:detail.pop(k) for k in ('A06','B07','timing_origin') if k in detail}
    detail.update(bottom_edge=report,published_full_s=total,native_sha256=hashlib.sha256(data[SCRIPT]).hexdigest())
    data[OVERLAP]=json_bytes(detail)
    return report


if __name__=='__main__':
    overview_name='四列排程校验.json'
    files={p.name:p.read_bytes() for p in DEST.iterdir() if p.is_file()}
    original=dict(files)
    result=update(files,overview_name)
    for name,payload in files.items():
        if payload!=original[name]:
            (DEST/name).write_bytes(payload)
    print(json.dumps(result,ensure_ascii=False))

