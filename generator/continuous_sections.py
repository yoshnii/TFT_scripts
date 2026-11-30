"""Four-column continuous reagent handoffs and their operation-table references."""
import csv
import hashlib
import io
import json
import re
from copy import deepcopy
from html import escape
from xml.etree import ElementTree as ET

from aliquot_outlet import flows
from build_four_column import SCRIPT, board
from dual_outlet import replace_flow, retime, xml
from loading_sections import LOAD_TABLE, SUCTION_TABLE, PAGE, OVERLAP, json_bytes
from overlap_waste_inlet import ordinary
from six_column_schedule import apart, seconds, write_frames
from update_waste_inlet_local import check_footprints
from scene import _gap
import geom

GROUPS = [
    (('A06','A08'), 'cDNA 排废、扩增液分装配送及同步合并'),
    (('B07','B08','B09','B11'), '接头分液排废、混匀及连接预混液配送合并'),
    (('B16','C02'), 'EDTA 混匀及纯化磁珠分装配送合并'),
]


def localise_wait(index):
    """While F1 is close, delay its neighbour alone. Keep every other native motion."""
    waste_flow, inlet_flow = index['A06'], index['A08']
    native = ordinary(waste_flow) + ordinary(inlet_flow)
    def outlet(rects):
        return frozenset(r for r in rects if r[1]>=170 or (r[0]>=58 and r[1]>=27))
    def inlet(i):
        return native[i][1] - outlet(native[i][1])
    # Identify the joined-clock pause caused by the bottom receiving rectangle.
    hold = (36,163,4,5)
    first_move = (37,163,4,5)
    stop = next(i for i in range(len(native)) if hold in inlet(i) and first_move not in inlet(i)
                and not apart(frozenset((first_move,)),outlet(native[i][1])))
    resume = next(i for i in range(stop+1,len(native)) if first_move in inlet(i))
    assert all(inlet(i)==inlet(stop) for i in range(stop,resume))
    saved = resume-stop-1
    assert saved>0
    fixed = frozenset((49,28+i*9,3,4) for i in range(16))
    def neighbour(rects):
        return {r for r in rects if 36<=r[0]<=41 and r[1:]==(163,4,5)}
    caught_up = next(i for i in range(resume,len(native)-saved)
                     if neighbour(inlet(i))==neighbour(inlet(i+saved)))
    result = native[:stop+1]
    for i in range(stop+1,len(native)-saved):
        s, old = native[i]
        guest = inlet(i+saved)
        w = outlet(old)
        if i<caught_up:
            delayed, ahead = neighbour(inlet(i)), neighbour(guest)
            assert len(delayed)==len(ahead)==1
            others = guest-ahead
            # The changed footprint stays inside row 16; all new encounters
            # retain six cells in transit and the native in-well clearance.
            for r in others:
                for packet in delayed:
                    if _gap(packet,r)<6:
                        assert (22<=r[0] and r[0]+r[2]<=58 and
                                any(27+9*j<=r[1] and r[1]+r[3]<=33+9*j for j in range(16))
                                and _gap(packet,r)>=geom.MIN_GAP)
            guest = others|delayed
        assert native[i+saved][0]==s and apart(guest-fixed,w)
        result.append((s,guest|w))
    assert result[-1]==native[-1] and len(result)>seconds(waste_flow)
    offset=0
    commands = list(waste_flow)+list(inlet_flow)
    for c in commands:
        end = len(result) if c is commands[-1] else offset+seconds(c)
        write_frames(c,result[offset:end])
        offset=end
    inlet_flow.set('Timeout',str(sum(seconds(c) for c in inlet_flow)))
    assert ordinary(waste_flow)+ordinary(inlet_flow)==result
    return dict(wait_start_s=stop, resume_s=resume, saved_s=saved, window_s=len(result),
                merge_s=next(i for i,state in enumerate(result) if state==result[-1]))


def refresh_tables(data, sections):
    by_cmd={c.get('ID'):(f,i) for f in sections for i,c in enumerate(f)}
    tables=[]
    for name in (LOAD_TABLE,SUCTION_TABLE):
        loading=name==LOAD_TABLE
        rows=list(csv.reader(io.StringIO(data[name].decode('utf-8-sig'))))
        if not loading:
            rows[0][3:5]=['吸液指令','吸液指令末帧号']
            rows[0][8:]=['继续所在文件','继续所在流程组编号','继续所在流程组名称','吸液后继续指令']
        for row in rows[1:]:
            flow,i=by_cmd[row[3]]
            row[1:3]=[flow.get('ID'),flow.get('Name')]
            if not loading:row[4]=str(len(flow[i]))
            n=sections.index(flow)
            following=flow if i+1<len(flow) else sections[n+1] if n+1<len(sections) else None
            fields=['','','','']
            if following is not None:
                cmd=following[i+1] if following is flow else following[0]
                fields=[SCRIPT,following.get('ID'),following.get('Name'),cmd.get('ID')]
            row[10 if loading else 8:]=fields
        out=io.StringIO(newline='')
        csv.writer(out).writerows(rows)
        data[name]=out.getvalue().encode('utf-8-sig')
        tables.append('<table>'+''.join('<tr>'+''.join(f'<{tag}>{escape(v)}</{tag}>' for v in row)+'</tr>'
                 for i,row in enumerate(rows) for tag in [('td' if i else 'th')])+'</table>')
    it=iter(tables)
    page,n=re.subn(r'<table>.*?</table>',lambda _:next(it),data[PAGE].decode(),flags=re.S)
    assert n==2
    data[PAGE]=page.encode()


def update(data,overview_name):
    board.configure()
    text=data[SCRIPT].decode()
    before=retime(ET.fromstring(text))
    index=flows(text)
    report=json.loads(data[overview_name])
    detail=json.loads(data[OVERLAP])
    pause=localise_wait(index)
    layout=ET.fromstring(data[SCRIPT+'.layout'])
    ui={f.get('ID'):f for f in layout.findall('Flow')}
    for keys,description in GROUPS:
        parts=[index[k] for k in keys]
        pos=list(index).index(keys[0])
        assert list(index)[pos:pos+len(keys)]==list(keys)
        merged=deepcopy(parts[0])
        merged.set('Name',keys[0]+' '+description)
        merged[:]=[]
        joins=[]
        items={c.get('ID'):c for f in parts for c in ui[f.get('ID')]}
        node=ui[merged.get('ID')]
        node.set('Name',merged.get('Name'));node[:]=[]
        for f in parts:
            assert f.get('Repeats')=='1' and not f.get('UnBrokenBlockList')
            if f.get('SyncEndingCmdList'):joins.append(f.get('SyncEndingCmdList'))
            for j,c in enumerate(f):
                if j==0 and len(merged):
                    assert c.get('PreTask')=='-1,UnTask'
                    c.set('PreTask',merged[-1].get('ID')+',FS')
                if '【手工吸液・组结束】' in c.get('Name'):
                    c.set('Name',c.get('Name').replace('【手工吸液・组结束】','【组内手工吸液】')
                          .replace('确认吸净后运行下一组','按吸液表在本指令内完成吸液，随后继续本组'))
                item=items[c.get('ID')]
                item.set('Position',f'0,{30*len(merged)}');item.set('Name',c.get('Name'))
                merged.append(c);node.append(item)
        assert len(joins)<=1
        if joins:merged.set('SyncEndingCmdList',joins[0])
        merged.set('Timeout',str(sum(seconds(f) for f in parts)))
        check_footprints(merged)
        for j,f in enumerate(parts):
            text=replace_flow(text,f.get('ID'),xml(merged) if not j else '')
        stages=report['stages']
        six=sum(stages[k]['six'] for k in keys)
        for k in keys[1:]:del stages[k]
        stages[keys[0]]=dict(six=six,four=seconds(merged))
    root=ET.fromstring(text);sections=list(root);total=retime(root)
    assert before-total==pause['saved_s']
    layout[:]=[ui[f.get('ID')] for f in sections]
    for a,b in zip(sections,sections[1:]):
        ET.SubElement(layout,'Arrow',{'StartID':a.get('ID'),'EndID':b.get('ID')})
    ET.indent(layout,space='  ')
    data[SCRIPT+'.layout']=ET.tostring(layout,encoding='utf-8',xml_declaration=True)
    data[SCRIPT]=text.encode()
    main=data['main.elab'].decode();assert main.count(f'Timeout="{before}"')==1
    data['main.elab']=main.replace(f'Timeout="{before}"',f'Timeout="{total}"').encode()
    refresh_tables(data,sections)
    report.update(full_s=total,through_recovery_s=report['through_recovery_s']-pause['saved_s'],
                  continuous_sections={keys[0]:list(keys) for keys,_ in GROUPS}, local_inlet_wait=pause)
    report['checks'].update(native_flows=len(root),native_relay_frames=sum(1 for _ in root.iter('RelayItem')))
    detail['A06'].update(all_wells_final_frame_s=pause['merge_s'],synchronous_merge_s=pause['merge_s'],window_s=pause['window_s'])
    detail.update(published_full_s=total,native_sha256=hashlib.sha256(data[SCRIPT]).hexdigest())
    data[overview_name]=json_bytes(report)
    data[OVERLAP]=json_bytes(detail)
    return pause
