"""Native first-frame loading and two-sided AMP delivery for the bottom-drain project."""
import copy
import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import geom
from project_structure import prepare_scripts
from update_parallel_local import register
from update_ready_parallel_local import check_dwell
from update_refill_local import FrameTrace
from update_transport_cleanup_local import last_hv, seed, validate_scene
from waste_recovery import boxes

SCRIPT = 'PTseq_16_A.elab'
# Independent S sample and E reagent additions share one stationary receiving frame.
JOINT = {'1000':'1002', '3000':'3002'}
BRIDGES = {'2000','3026','3041','4000'}


def amp_delivery(root, dual):
    native = {int(f.get('ID')):f for f in root}
    p = seed(native[1022][0][0], [('', .5)])
    for d in p.S.drops.values():
        d.a06_authorized_padding = True
    p.S.amp_dual_entry = dual
    trace = FrameTrace(p)
    p.add_reagent('A', 'AMP', 'AMP', 2.)
    flows = prepare_scripts(p.segs, root.get('ChipsetType'), 1)[0][0].flows
    result = register(flows[-1], 50001, native)
    if not dual:
        assert ET.tostring(result) == ET.tostring(native[50001])
    assert result[0][0].attrib == native[50001][0][0].attrib
    check_dwell(p, trace)
    validate_scene(p, 'A08')
    leaves = sorted((v['name'], v['row'], v['actual_ul'], tuple(v['shape'])) for v in p.S.native_leaf_events)
    assert len(leaves)==32 and all(v==1. and shape==(4,5) for _,_,v,shape in leaves)
    assert all(sum(row==r for _,row,_,_ in leaves)==2 for r in range(1,17))
    ready = next(e['step'] for e in p.S.pipeline_events if e['kind']=='all_ready')
    fusion, = p.S.reaction_merge_events
    assert fusion['contact_step'] > ready and sorted(fusion['rows']) == list(range(1,17))
    assert len(p.S.drops)==16 and all(d.vol==2.5 for d in p.S.drops.values())
    # Count channel travel from the exported frames, independent of motion callback order.
    simultaneous_ms = 0
    peak = 0
    for frame in result[0]:
        leaves_in_lane = [(x,y) for x,y,w,h in boxes(frame.get('RelayCode'))
                          if y>=23 and (w,h)==(4,5) and x in (6,46)]
        xs = {x for x,y in leaves_in_lane}
        peak = max(peak,len(leaves_in_lane))
        if xs=={6,46}:
            simultaneous_ms += int(frame.get('Duration'))
        for x,y,w,h in boxes(frame.get('RelayCode')):
            if y+h>23:
                assert x+w<=50, ('A08 foreign column',x,y,w,h)
    return result, leaves, dict(seconds=int(result.get('Timeout')),peak_channel_packets=peak,
                                both_channels_occupied_ms=simultaneous_ms)


def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as file:
        return list(csv.reader(file))


def store_rows(path, table):
    with path.open('w',encoding='utf-8-sig',newline='') as file:
        csv.writer(file).writerows(table)


def native_text(text, originals, retained):
    def rewrite(match):
        fid=match[1]
        if fid not in retained:
            return ''
        new=ET.tostring(retained[fid], encoding='unicode').strip()
        return match[0] if new==originals[fid] else new
    return re.sub(r'<Flow\b(?=[^>]*\bID="(\d+)")[^>]*>[\s\S]*?</Flow>',rewrite,text)


def set_names(flow, layout, name):
    flow.set('Name',name);layout.set('Name',name)


def apply(folder):
    path=folder/SCRIPT
    text=path.read_text()
    root=ET.fromstring(text)
    order=[f.get('ID') for f in root]
    flows={f.get('ID'):f for f in root}
    original={i:ET.tostring(f,encoding='unicode').strip() for i,f in flows.items()}
    drawing=ET.parse(folder/(SCRIPT+'.layout'))
    layouts={f.get('ID'):f for f in drawing.findall('Flow')}
    load=rows(folder/'手工加液顺序.csv')
    aspirate=rows(folder/'手工吸液顺序.csv')
    gates={r[1] for r in load[1:]}
    old_time=sum(int(f.get('Timeout'))*int(f.get('Repeats')) for f in root)

    _, leaf_map, before_stats=amp_delivery(root,False)
    optimized, new_leaf_map, after_stats=amp_delivery(root,True)
    assert leaf_map==new_leaf_map and after_stats['seconds']<before_stats['seconds']
    assert after_stats['both_channels_occupied_ms']>0
    flows['50001']=optimized

    # The right-fed wells finish four cells nearer the A09 mixing start. Let
    # the other eight catch up during A09's existing leftward positioning.
    final=sorted(boxes(last_hv(optimized).get('RelayCode')),key=lambda b:b[1])
    for relay in flows['1026'][0]:
        old_boxes=boxes(relay.get('RelayCode'))
        assert len(old_boxes)==len(final)==16
        target={y:(x,w,h) for x,y,w,h in final}
        changed=[]
        for x,y,w,h in old_boxes:
            stop,fw,fh=target[y];assert (w,h)==(fw,fh)
            changed.append((min(x,stop),y,w,h))
        relay.set('RelayCode',';'.join(map(geom.emit,changed)))

    entry={}  # original loading section -> new section and loading command
    names={i:f.get('Name').split()[0] for i,f in flows.items()}
    for source in order:
        if source not in gates:continue
        donor=flows[source]
        if source in JOINT:
            dest=JOINT[source]
            # Both physical port sets must be present in the retained frame.
            assert set(boxes(last_hv(donor).get('RelayCode'))) <= set(boxes(last_hv(flows[dest]).get('RelayCode')))
            entry[source]=(dest,flows[dest][-1].get('ID'))
            del flows[source]
            continue
        if source in JOINT.values():
            cmd=donor[-1];assert len(cmd)==1
            del donor[:-1];del layouts[source][:-1]
            cmd.set('PreTask','-1,UnTask');layouts[source][0].set('Position','0,0')
            donor.set('Timeout',cmd.get('Timeout'))
            title={'1002':'A02 样本与 G4 同帧承接','3002':'B02 归一化产物与 G8 同帧承接'}[source]
            set_names(donor,layouts[source],title)
            cmd.set('Name',title+' · 加液后进入下一流程组')
            layouts[source][0].set('Name',cmd.get('Name'))
            entry[source]=(source,cmd.get('ID'))
            continue

        i=order.index(source);dest=order[i+1];prev=order[i-1]
        flow=flows[dest];layout=layouts[dest];original_cmd=flow[0]
        assert original_cmd.get('Component')=='HighVoltage' and original_cmd.get('PreTask')=='-1,UnTask'
        assert original_cmd.get('Params')=='SCRIPTCYCLE_FALSE' and len(original_cmd)>1
        old_gate=donor[-1]
        first=original_cmd[0]
        old_boxes=boxes(old_gate[0].get('RelayCode'));first_boxes=boxes(first.get('RelayCode'))
        if len(donor)==1:
            assert sorted(old_boxes)==sorted(first_boxes),source
        else:
            assert [b for b in old_boxes if b[1]<23]==[b for b in first_boxes if b[1]<23]
            def residents(rects):return sorted(b for b in rects if b[1]>=23)
            previous=residents(boxes(last_hv(flows[prev]).get('RelayCode')))
            mid=residents(old_boxes);following=residents(first_boxes)
            delta=1 if source in BRIDGES else 0
            assert [(x+delta,y,w,h) for x,y,w,h in previous]==mid
            assert [(x+1,y,w,h) for x,y,w,h in mid]==following
        if source in BRIDGES:
            # The removed preparation contained a real one-cell sample move.
            # Use the existing post-sync Delay/FS pattern from R09/R14.
            prior=flows[prev];sync=prior.get('SyncEndingCmdList').split(',')
            timer,=[c for c in prior if c.get('ID') in sync and c.get('Component')=='Delay']
            bridge=copy.deepcopy(donor[0]);del bridge[1:]
            assert boxes(bridge[0].get('RelayCode'))==mid and bridge[0].get('Duration')=='1000'
            bridge.set('Timeout','1');bridge.set('Name','常驻液滴向下一步逐格衔接')
            bridge.set('PreTask',timer.get('ID')+',FS');prior.append(bridge)
            prior.set('Timeout',str(int(prior.get('Timeout'))+1))
            box=copy.deepcopy(layouts[source][0]);box.set('Name',bridge.get('Name'))
            y=max(float(c.get('Position').split(',')[1]) for c in layouts[prev])
            box.set('Position',f'0,{y+30:g}');layouts[prev].append(box)

        # Split out exactly the existing first frame. Component debug can now
        # drive only the receiving electrodes; continuous playback has no new wait.
        first_cmd=copy.deepcopy(old_gate)
        first_cmd[0].attrib=dict(first.attrib)
        seconds,rem=divmod(int(first.get('Duration')),1000);assert seconds and not rem
        first_cmd.set('Timeout',str(seconds));first_cmd.set('PreTask','-1,UnTask')
        title='首帧加液 · '+next(r[4]+' '+r[5] for r in load[1:] if r[1]==source)
        first_cmd.set('Name',title);gate_id=first_cmd.get('ID')
        del original_cmd[0];original_cmd.set('PreTask',gate_id+',FS')
        original_cmd.set('Timeout',str(int(original_cmd.get('Timeout'))-seconds))
        for j,r in enumerate(original_cmd,1):r.set('ItemID',str(j))
        flow.insert(0,first_cmd)
        for c in layout:
            x,y=c.get('Position').split(',');c.set('Position',f'{x},{float(y)+30:g}')
        box=copy.deepcopy(layouts[source][-1]);box.set('Name',title);box.set('Position','0,0');layout.insert(0,box)
        entry[source]=(dest,gate_id);del flows[source]

    # The editor follows Arrow edges. Emit the actual native order so deleted
    # nodes cannot remain on screen or break the route to a surviving section.
    assert all(n.tag in ('Flow','Arrow') for n in drawing.getroot())
    del drawing.getroot()[:]
    for j,(i,flow) in enumerate(flows.items()):
        layout=layouts[i]
        layout.set('Position',f'35,{14+104.406*j:g}')
        assert [c.get('ID') for c in layout]==[c.get('ID') for c in flow]
        drawing.getroot().append(layout)
    for a,b in zip(flows,list(flows)[1:]):
        ET.SubElement(drawing.getroot(),'Arrow',{'EndID':b,'StartID':a})
    assert list(flows)[:2]==['1002','50000'] and len(entry)==len(load)-1
    for r in load[1:]:
        fid,cmd=entry[r[1]]
        r[1:4]=[fid,flows[fid].get('Name'),cmd]
        next_id=order[order.index(fid)+1] if fid in JOINT.values() else fid
        r[-2:]=[next_id,flows[next_id].get('Name')]
    load[0][3]='首帧承接指令'
    for r in aspirate[1:]:
        if r[-2] in entry:
            fid=entry[r[-2]][0];r[-2:]=[fid,flows[fid].get('Name')]

    final_text=native_text(text,original,flows)
    total=sum(int(f.get('Timeout'))*int(f.get('Repeats')) for f in flows.values())
    main=ET.parse(folder/'main.elab');main.getroot()[0].set('Timeout',str(total))
    details=dict(removed_sections=[names[i] for i in order if i not in flows],manual_additions=len(load)-1,
                 start_section='A02',a08_before=before_stats,a08_after=after_stats,
                 before_seconds=old_time,after_seconds=total,saved_seconds=old_time-total)
    report_path=folder/'底边排废计时对照.json';report=json.loads(report_path.read_text())
    assert report['test_seconds']==old_time
    report.update(original_bottom_drain_seconds=old_time,test_seconds=total,direct_loading=details,
                  combined_saved_seconds=report['main_seconds']-total,
                  script_sha256=hashlib.sha256(final_text.encode()).hexdigest())
    path.write_text(final_text);drawing.write(folder/(SCRIPT+'.layout'),encoding='utf-8')
    main.write(folder/'main.elab',encoding='utf-8')
    store_rows(folder/'手工加液顺序.csv',load);store_rows(folder/'手工吸液顺序.csv',aspirate)
    page=folder/'手工加液运行.html'
    prefix=page.read_text().split('<h2>')[0]
    tip='<p>A02、B02各在同一帧承接两项加液。其他加液直接使用所在流程组首帧。手工操作时可单独调试表中的首帧承接指令，加好后运行表中续行流程组。连续运行不自动等待加液。</p>'
    tables=[]
    for name,table in [('手工加液顺序',load),('手工吸液顺序',aspirate)]:
        tables.append('<h2>'+name+'</h2><table border="1">'+''.join('<tr>'+''.join('<td>'+escape(s)+'</td>' for s in row)+'</tr>' for row in table)+'</table>')
    page.write_text(prefix+tip+''.join(tables)+'</html>')
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    return report
