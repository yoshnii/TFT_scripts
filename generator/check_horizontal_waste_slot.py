"""Verify emitted native relay streams against the versioned bottom-drain project."""
import csv
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from horizontal_waste_slot import SOURCE, DEST, OLD_MODEL, MODEL, OLD_PORTS, SCRIPT, PACKET, TOP, labels


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.reader(f))


def check():
    src = ET.parse(SOURCE / SCRIPT).getroot()
    dst = ET.parse(DEST / SCRIPT).getroot()
    project = ET.parse(DEST / (DEST.name+'.elabprj')).getroot()
    assert project.get('Target') == DEST.name
    assert project.get('ChipModel') == dst.get('ChipsetType') == MODEL
    for ref in project.findall('file'):
        path = DEST / (ref.get('include')+'.elab')
        assert ET.parse(path).getroot().get('ChipsetType') == MODEL
        assert Path(str(path)+'.layout').is_file()
    geom = read_rows(DEST / (MODEL+'.csv'))
    base = read_rows(SOURCE / (OLD_MODEL+'.csv'))
    assert geom[:-20] == [r for r in base if tuple(r) not in OLD_PORTS]
    for i,(typ,x,y,w,h) in enumerate(geom[-20:]):
        assert typ == 'WarnLine' and float(y)==TOP+i/4 and float(h)==.25
        assert float(x) < 46 and float(x)+float(w)>216
    expected = {str(s['id']):s for s in json.loads((SOURCE/'底边排废计时对照.json').read_text())['sections']}
    assert len(src)==len(dst)
    result = {}
    drawing = ET.parse(DEST / (SCRIPT+'.layout')).getroot()
    for a,b in zip(src,dst):
        fid = a.get('ID')
        entry = drawing.find(f"Flow[@ID='{fid}']")
        assert entry.get('Name') == b.get('Name') == labels(a.get('Name'))
        assert a.keys()==b.keys() and all(a.get(k)==b.get(k) for k in a.keys() if k!='Name')
        assert len(a)==len(b)==len(entry)
        n = 0
        for ac,bc,node in zip(a,b,entry):
            assert node.get('ID')==bc.get('ID')==ac.get('ID')
            assert bc.get('Name')==node.get('Name')==labels(ac.get('Name'))
            assert {k:v for k,v in ac.items() if k!='Name'}=={k:v for k,v in bc.items() if k!='Name'}
            assert len(ac)==len(bc)
            previous = set()
            for ar,br in zip(ac,bc):
                assert ar.tag==br.tag and ar.keys()==br.keys()
                assert all(ar.get(k)==br.get(k) for k in ar.keys() if k!='RelayCode')
                old = ar.get('RelayCode','').split(';')
                new = br.get('RelayCode','').split(';')
                if fid not in expected or ac is not a[-1]:
                    assert old == new
                    continue
                filtered = []
                for code in filter(None,old):
                    y,x,h,w = map(int,PACKET.fullmatch(code).groups())
                    if x==46 and y+h-1 > TOP:
                        continue
                    filtered.append(code)
                assert list(filter(None,new))==filtered
                current = set(filtered)
                for code in current:
                    y,x,h,w=map(int,PACKET.fullmatch(code).groups())
                    if y+h-1==TOP:
                        assert x==46 and h==4 and w in (3,4)
                        assert f'({y-1},{x})({h},{w})' in previous
                        n+=1
                for code in previous:
                    y,x,h,w=map(int,PACKET.fullmatch(code).groups())
                    if y+h-1==TOP:
                        assert code not in current
                        assert not any(other.startswith(f'({y+1},{x})') for other in current)
                previous=current
        if fid in expected:
            assert n==expected[fid]['packets']
            result[expected[fid]['section']]=dict(drops=n, volume_uL=expected[fid]['volume_ul'])
    assert len(result)==9 and sum(v['drops'] for v in result.values())==496
    total=sum(int(f.get('Timeout'))*int(f.get('Repeats')) for f in dst)
    assert total==int(ET.parse(DEST/'main.elab').getroot()[0].get('Timeout'))
    assert len(read_rows(DEST/'手工吸液顺序.csv'))==5
    assert len(read_rows(DEST/'手工加液顺序.csv'))==18
    return dict(source_commit='31a282d', sections=result, first_contact_row=TOP, next_frame_off=True,
                total_seconds=total, hardware_run=False, script_sha256=hashlib.sha256((DEST/SCRIPT).read_bytes()).hexdigest())


if __name__=='__main__':
    (DEST/'横槽排废校验.json').write_text(json.dumps(check(),ensure_ascii=False,indent=2)+'\n')
