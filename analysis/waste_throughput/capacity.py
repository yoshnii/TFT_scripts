"""Full-program resource accounting. The installed project runs one column."""
from pathlib import Path
from xml.etree import ElementTree as ET
import math

# Edge ports occupied by one column's native reagent run. Two simultaneous
# groups on two ports each requires remapping the second group's ports.
PORTS = {'A02':2,'A03':2,'A08':2,'R02':4,'B02':1,'B03':1,'B11':2,'B15':1,'C02':2}
WASTE = {'R05','R06','C05','C06'}
OTHER_WASTE = {'A06','B07','R19','C15','C18'}

def read_program(source):
    p=Path(source)/'projects/PTseq_SIRO16_A_10x_bottom_drain/PTseq_16_A.elab'
    return {f.get('Name').split()[0]:int(f.get('Timeout')) for f in ET.parse(p).getroot()}

def sequence(base, results, inlet, cols):
    times=dict(base)
    variants=('serial','meter') if cols==6 else ('wide+meter+return',)*2
    for label,variant in zip(('R05','C05'),variants):
        pair=results[label,variant]
        for row in pair['timings']:
            times[row['section']]=row['new_s']
        times[label]-=pair['overlap']['saved']
    times['R02']=inlet['seconds']
    return times

def capacity(times,cols,model):
    total=0
    for key,secs in times.items():
        waves=1
        if model!='ideal':
            if key in PORTS:
                waves=cols if model=='exclusive' else math.ceil(cols/(4//PORTS[key]))
            elif key in WASTE:
                waves=2 if cols==6 or model=='one_drain' else 1
            elif key in OTHER_WASTE:
                waves=2
        total+=secs*waves
        if key=='C12':
            recovery=total
    return dict(columns=cols,samples=cols*16,model=model,to_product=recovery,
                to_clean=total,samples_per_hour=cols*16*3600/total)
