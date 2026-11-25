"""Offline accounting for PTseq and WGS16. Source projects remain read-only."""
import argparse
import csv
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET


def electrode_frames(command):
    frames = []
    for relay in command:
        ms = int(relay.get('Duration'))
        assert ms % 1000 == 0
        setting = tuple(relay.get(k) for k in ('Amp', 'WaveForm', 'Freq'))
        matches = re.findall(r'\((\d+),(\d+)\)\((\d+),(\d+)\)', relay.get('RelayCode', ''))
        rects = frozenset((int(x), int(y), int(w), int(h)) for y,x,h,w in matches)
        assert len(matches) == len(set(filter(None, relay.get('RelayCode','').split(';'))))
        frames.extend([(setting,rects)]*(ms//1000))
    return frames


def decode(flow):
    # For the overlap probes (not the PCR block), expand native FS/SS and
    # extend SCRIPTCYCLE_TRUE exactly to the synchronized timer's endpoint.
    assert not flow.get('UnBrokenBlockList')
    frames = [None]*int(flow.get('Timeout'))
    clocks = {}
    for command in flow:
        parent,kind = command.get('PreTask').split(',')
        start = 0 if parent == '-1' else clocks[parent][int(kind == 'FS')]
        duration = int(command.get('Timeout'))
        clocks[command.get('ID')] = (start,start+duration)
        if command.get('Component') != 'HighVoltage':
            continue
        cycle = electrode_frames(command)
        assert len(cycle) == duration
        if command.get('Params') == 'SCRIPTCYCLE_TRUE':
            peers = next(s.split(',') for s in flow.get('SyncEndingCmdList').split(';') if command.get('ID') in s.split(','))
            timer = next(c for c in flow if c.get('ID') in peers and c.get('Component')=='Delay')
            duration = int(timer.get('Timeout'))
        for i in range(duration):
            assert frames[start+i] is None
            frames[start+i] = cycle[i%len(cycle)]
    assert all(item is not None for item in frames)
    return frames


def gap(a,b):
    return max(max(a[i],b[i])-min(a[i]+a[i+2],b[i]+b[i+2]) for i in (0,1))


def overlaps(previous, delivery, allow_corridor=False):
    prev=decode(previous)
    nxt=decode(delivery)
    prefix=[]
    for setting,rects in nxt:
        residents=frozenset(r for r in rects if 10<=r[0] and r[0]+r[2]<=46 and r[1]>=27)
        guests=rects-residents
        outside=lambda r:r[1]+r[3]<=23 or (allow_corridor and r[0]+r[2]<=10)
        if len(residents)!=16 or not guests or any(not outside(r) for r in guests):
            break
        assert {(r[1]-27)//9 for r in residents}==set(range(16))
        prefix.append((setting,residents,guests))
    # Keep every resident positioning frame, plus at least 4 s for the final
    # resident shape. Only the subsequent static resident hold may be covered.
    last_change=max((i for i in range(1,len(prefix)) if prefix[i][1]!=prefix[i-1][1]),default=0)
    keep=min(last_change+4,len(prefix))
    for saving in range(min(len(prefix)-keep,len(prev)),0,-1):
        # Native guest movements, durations and drive are replayed unchanged.
        # Previous resident program runs in full, followed by its own native
        # positioning prefix. At the join both guest and resident masks match.
        resident_stream=prev[-saving:]+[(s,r) for s,r,g in prefix[:len(prefix)-saving]]
        for (setting,residents),(next_setting,_,guests) in zip(resident_stream,prefix,strict=True):
            if setting!=next_setting or any(gap(r,g)<6 for r in residents for g in guests):
                break
        else:
            assert resident_stream[-1][1]==prefix[-1][1]
            return dict(eligible_prefix=len(prefix),resident_keep=keep,overlap=saving)
    return dict(eligible_prefix=len(prefix),resident_keep=keep,overlap=0)


def interior_translations(cycle):
    frames=electrode_frames(cycle)
    shifts=[]
    for (a,old),(b,new) in zip(frames,frames[1:]):
        dx=0
        if a==b and len(old)==len(new)==16:
            for direction in (-1,1):
                if {(x+direction,y,w,h) for x,y,w,h in old}==new:
                    dx=direction
        shifts.append(dx)
    # Exclude endpoints and reversals. The proposed 750 ms affects only a
    # frame strictly inside an uninterrupted one-cell translation.
    return sum(a==b!=0 for a,b in zip(shifts,shifts[1:]))


def delivery_windows(flow):
    frames=decode(flow)
    # Actual area frame crossing the bottom edge of the top reagent band.
    # Track any footprint outside the reaction wells, rather than guessing
    # packet identity from a cropped image.
    def resident(r):
        x,y,w,h=r
        return x>=10 and x+w<=46 and 27<=y<=167 and (y-27)%9+h<=6
    first=next(i for i,(_,rects) in enumerate(frames)
               if any(not resident(r) and r[1]+r[3]>23 for r in rects))
    last=max(i for i,(_,rects) in enumerate(frames)
             if any(not resident(r) and r[1]<23 for r in rects))
    assert 0<=first<=last<len(frames)
    return dict(before_first_exit=first,dispatch=last+1-first,
                after_last_top_clear=len(frames)-last-1)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('workspace',type=Path)
    opt=ap.parse_args()
    test=opt.workspace/'实验/TFT片上测试'
    pt=test/'TFT_scripts/projects/PTseq_SIRO16_A_10x_bottom_drain/PTseq_16_A.elab'
    wgs=next((opt.workspace/'其他').rglob('PF_L1_2603040_16.elab'))
    flows={f.get('Name').split()[0]:f for f in ET.parse(pt).getroot()}
    ref={f.get('ID'):f for f in ET.parse(wgs).getroot()}
    source_sha=sha256(pt.read_bytes()).hexdigest()
    old=json.loads((Path(__file__).resolve().parent.parent/'waste_throughput/results.json').read_text())
    assert source_sha == old['native_sha256']
    ledger=test/'片上测试1/全程时间对照_20261125.csv'
    totals={k:Counter() for k in ('PTseq16','WGS16')}
    for row in csv.DictReader(ledger.open(encoding='utf-8-sig')):
        if row['工程'] in totals and row['交付节点']=='至成品回收':
            totals[row['工程']][row['归类']]+=int(row['计入该类秒数'])
    assert sum(totals['PTseq16'].values())==31213 and sum(totals['WGS16'].values())==6976
    candidates= [('A06','A08'),('B09','B11'),('B16','C02')]
    overlap={a+'→'+b:overlaps(flows[a],flows[b]) for a,b in candidates}
    corridor={a+'→'+b:overlaps(flows[a],flows[b],True) for a,b in candidates}
    mix={}
    interiors={}
    for name,flow in flows.items():
        for c in flow:
            if '10次' in c.get('Name'):
                period=int(c.get('Timeout'))//10
                cycle=next(x for x in flow if x.get('ID')==c.get('PreTask').split(',')[0])
                assert len(electrode_frames(cycle))==period
                mix[name]=period
                interiors[name]=interior_translations(cycle)
    feed_windows={k:delivery_windows(flows[k]) for k in ("A03","A08","R02","B03","B11","B15","C02")}
    gradient=sum(v for k,v in mix.items() if k!='C14')
    pcr=flows['A10']
    block=json.loads(pcr.get('UnBrokenBlockList'))[0]
    heat=[]
    hold=0
    for c in pcr:
        n=block['Cycle'] if int(c.get('ID')) in block['IDList'] else 1
        if c.get('Component')=='Heater1': heat.extend([int(c.get('Timeout'))]*n)
        if c.get('Component')=='Delay': hold+=n*int(c.get('Timeout'))
    assert len(heat)==93 and sum(heat)+hold+5==9905
    savings=sum(max(r['overlap'],corridor[k]['overlap']) for k,r in overlap.items())
    new={}
    for cols,prior in old['adjusted_single_column'].items():
        n=int(cols)
        mid=0
        for code,seconds in prior.items():
            mid+=seconds
            if code=='C12': break
        primary=next(m for m in old['models'] if m['columns']==n and m['model']=='ports')
        end=primary['to_clean']-savings
        new[cols]=dict(product_16=mid-savings,clean_16=sum(prior.values())-savings,
                       full_product=primary['to_product']-savings,full_clean=end,
                       full_per_hour=16*n*3600/end)
    prep=Counter()
    for code in 'A02 A03 A08 R02 B02 B03 B07 B08 B11 B15 C02'.split():
        prep[code]=int(flows[code].get('Timeout'))-(179 if code=='B07' else 0)
    assert sum(prep.values())==totals['PTseq16']['进样与试剂配送']
    # The first WGS cleanup resuspends beads in TE and adapter. The final
    # two elutions are the closer comparator to PTseq's final two.
    def sumflows(model,ids):
        return sum(int(model[k].get('Timeout')) for k in ids.split())
    elution_pairs=[(sumflows(flows,'R08 R09 R11 R13 R14 R16'),sumflows(ref,'54 59')),
                   (sumflows(flows,'C08 C09 C11 C12'),sumflows(ref,'118 119 321 123 125 414 415 419 422 424'))]
    assert tuple(map(sum,zip(*elution_pairs)))==(3840,949)
    # Disjoint, signed contributions. All three new overlaps are allocated
    # to delivery, whose static waiting time disappears.
    differences={k:v-totals['WGS16'][k] for k,v in totals['PTseq16'].items()}
    contributions={}
    for cols,baseline in old['adjusted_single_column'].items():
        d=differences.copy()
        d['进样与试剂配送']+=baseline['R02']-1424-savings
        d['分取与液相排废']+=sum(baseline[k]-int(flows[k].get('Timeout')) for k in 'R05 R06 C05 C06'.split())
        assert sum(d.values())==new[cols]['product_16']-6976
        contributions[cols]=d
    assert sum(differences.values())==31213-6976
    print(json.dumps(dict(source_sha=source_sha,wgs_sha=sha256(wgs.read_bytes()).hexdigest(),totals=totals,
         delivery=prep,feed_windows=feed_windows,elution_pairs=elution_pairs,base_difference=differences,
         candidate_difference=contributions,estimated_times=new,interior_moves_per_round=interiors,mixing_periods=mix,per_round_to_product=gradient,prefix_overlap=overlap,corridor_overlap=corridor,pcr_hold=hold,
         wgs_program_s=sum(int(f.get('Timeout')) for f in ref.values())),ensure_ascii=False,indent=2))
if __name__=='__main__':
    main()
