"""Reconcile the two native 16-sample programs and project explicit port-sharing scenarios."""
import csv,hashlib,json,math
from collections import Counter,defaultdict
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'generator'))
from update_six_column_local import PROJECT,SCRIPT,retime

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def breakdown(wgs):
    rows=list(csv.DictReader((HERE/'WGS16分项.csv').open(encoding='utf-8')))
    byid=defaultdict(Counter)
    total=Counter()
    assert sha_wgs=='9420afc02dbb575e59dfd05893d9af6104f97e2d2e6fab0356e239b92d62003c'
    for r in rows:byid[r['流程编号']][r['归类']]+=int(r['秒'])
    assert set(byid)=={f.get('ID') for f in wgs}
    for f in wgs:
        cats=byid[f.get('ID')]
        assert sum(cats.values())==int(f.get('Timeout'))*int(f.get('Repeats'))
        total.update(cats)
    return total

def classify(f):
    k=f.get('Name').split()[0]
    s=int(f.get('Timeout'))
    if k=='A05':return {'非PCR温控':s-1,'进样与试剂配送':1}
    if k=='B07':return {'进样与试剂配送':int(f[0].get('Timeout')),'分取与液相排废':int(f[1].get('Timeout'))}
    groups={'PCR':'A10','独立混匀':'A04 A09 R03 B04 B09 B12 B16 C03',
            '非PCR温控':'B05 B13','分取与液相排废':'A06 R05 R06 C05 C06',
            '洗脱回溶与产物回收':'R07 R08 R09 R11 R12 R13 R14 R16 C07 C08 C09 C10 C11 C12',
            '结合孵育及磁吸':'R04 C04','排珠与清理':'R17 R18 R19 C13 C14 C15 C16 C17 C18',
            '进样与试剂配送':'A01 A02 A03 A07 A08 R01 R02 B01 B02 B03 B06 B08 B10 B11 B14 B15 C01 C02'}
    cat,=[c for c,keys in groups.items() if k in keys.split()]
    return {cat:s}

def capacity(t,cols,ports_per_wave=4,sets=1,band_by_code=None):
    # Retain native waves for an entire section. The preceding work covers
    # only the first reagent wave, so add the hidden time back for extra waves.
    e={'A02':2,'A03':2,'A07':2,'A08':2,'R01':4,'R02':4,'B02':1,'B03':1,
       'B10':2,'B11':2,'B14':1,'B15':1,'C01':2,'C02':2}
    f={'A06':2,'B07':1,'R05':4,'R06':4,'C05':4,'C06':4,'R19':4,'C15':4,'C18':4}
    hidden={'A08':275,'B11':130,'C02':137}
    total=0
    for k,s in t.items():
        waves=1
        if k in e:waves=math.ceil(cols/max(1,ports_per_wave//e[k]))
        if k in f:waves=math.ceil(cols/max(1,4*sets//f[k]))
        # B15 contains an added 1 s G16 loading frame already counted for
        # wave one. Per extra wave, reserve the larger time to stay conservative.
        duration=waves*s+(waves-1)*hidden.get(k,0)
        if band_by_code and f.get(k)==4:
            # Single shared bottom band. Reserve vertical transit for the whole
            # section for adjacent partners on the six-column layout. Odd
            # columns go first, then even. Four-column twins have separate lanes.
            starts=[]
            for j in range(cols):
                start=starts[-1]+band_by_code[k] if j else 0
                if cols==6 and j>=3:start=max(start,starts[j-3]+s)
                starts.append(start)
            duration=starts[-1]+s
        total+=duration
        if k=='C12':product=total
    return dict(product=product,clean=total,samples_per_hour=round(cols*16*3600/total,3))

p=PROJECT/SCRIPT
wgs_path,=(ROOT.parents[2]/'其他').rglob('PF_L1_2603040_16.elab')
sha_wgs=sha(wgs_path)
wgs=ET.parse(wgs_path).getroot()
f=list(ET.parse(p).getroot())
native=retime(f)
assert native==int(ET.parse(PROJECT/'main.elab').getroot()[0].get('Timeout'))
wg=breakdown(wgs)
pt=Counter()
t={}
for x in f:
    k=x.get('Name').split()[0]; t[k]=int(x.get('Timeout'))
    if 'C12' not in t or k=='C12':pt.update(classify(x))
ordered=sorted(((k,pt[k],wg[k],pt[k]-wg[k]) for k in pt),key=lambda r:-r[-1])
gap=sum(pt.values())-sum(wg.values())
evidence=json.loads((HERE/'trials.json').read_text())
def variant(cols):
    tt=t.copy()
    mode='wide' if cols==4 else 'base'
    for a,b in [('R05','R06'),('C05','C06')]:
        tt[a],tt[b]=evidence[a][mode]['seconds']
    tt['R02']=evidence['R02'][mode]['seconds']
    return tt
model={}
for cols in (6,4):
    tt=variant(cols)
    model[str(cols)]={s:capacity(tt,c,n,sets) for s,c,n,sets in [
        ('single_column',1,4,1),('shared_F',cols,4,1),('two_F_sets',cols,4,2),
        ('exclusive_inlet',cols,1,1)]}
    from outlet import band
    waste_codes='A06 B07 R05 R06 C05 C06 R19 C15 C18'.split()
    bands={k:band(next(x for x in f if x.get('Name').split()[0]==k)) for k in waste_codes}
    if cols==4:
        for a,b in [('R05','R06'),('C05','C06')]:
            bands[a],bands[b]=evidence[a]['wide']['bottom_band_s']
    model[str(cols)]['shared_bottom_band']=capacity(tt,cols,band_by_code=bands)
    model[str(cols)]['band_seconds']=bands
    assert model[str(cols)]['single_column']['clean']==sum(tt.values())
assert sum(pt.values())==model['6']['single_column']['product']
assert native==model['6']['single_column']['clean']
out=dict(main_hash=sha(p),wgs_hash=sha_wgs,counts=[len(f),len(wgs)],pt_product=sum(pt.values()),wgs_product=sum(wg.values()),
         difference=gap,pcr_share=pt['PCR']/gap,non_pcr_gap=gap-pt['PCR'],by_category=ordered,capacity=model)
print(json.dumps(out,indent=2,ensure_ascii=False))
