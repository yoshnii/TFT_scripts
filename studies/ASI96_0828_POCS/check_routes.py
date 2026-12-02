"""Reachability of an intact packet, with the real 0828 chip rectangles."""
import csv
import json
import math
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
with (ROOT / 'ChipArea_192_256_96_V0.3.csv').open() as source:
    regions = {}
    for row in csv.DictReader(source):
        box = tuple(float(row[k]) for k in ('StartX','StartY','Width','Height'))
        regions.setdefault(row['Type'], []).append(box)

def reachable(column, row, size, endpoint, other_tec=False, vacant_wells=False):
    w,h = size
    target = sorted(regions['Rec'], key=lambda r:(r[0],r[1]))[(column-1)*8+row-1]
    x,y,rw,rh = map(int,target)
    heater = next(r for r in regions['Tec'] if r[0] <= x+rw/2 < r[0]+r[2])
    width,height=257-w,193-h
    valid=[bytearray([1])*width for _ in range(height)]
    def exclude(box,gap):
        a,b,bw,bh=box
        x1=max(0, math.floor(a-w-gap)+1)
        x2=min(width, math.ceil(a+bw+gap))
        for yy in range(max(0, math.floor(b-h-gap)+1),min(height,math.ceil(b+bh+gap))):
            valid[yy][x1:x2]=bytes(x2-x1)
    for r in regions['ReagentWell']: exclude(r,1)
    for r in regions['Rec']:
        if r!=target and (not vacant_wells or r[0] in (101,155)): exclude(r,0)
    if not other_tec:
        for r in regions['Tec']:
            if r!=heater: exclude(r,0)
    queue=deque()
    for yy in range(y,y+rh-h+1):
        for xx in range(x,x+rw-w+1):
            if valid[yy][xx]:
                valid[yy][xx]=0
                queue.append((xx,yy,0))
    while queue:
        xx,yy,steps=queue.popleft()
        if yy==endpoint:return steps
        for dx,dy in ((0,1),(0,-1),(1,0),(-1,0)):
            i,j=xx+dx,yy+dy
            if 0<=i<width and 0<=j<height and valid[j][i]:
                valid[j][i]=0
                queue.append((i,j,steps+1))
    return None

if __name__=='__main__':
    output={}
    for shape in ((4,4),(5,5)):
        for policy,cols,allow_tec,allow_vacant in (
            ('5_8_corridors',(5,8),False,False),
            ('5_8_vacant_same_tec',(5,8),False,True),
            ('5_8_all_tec_corridors',(5,8),True,False),
            ('1_12_corridors',(1,12),False,False)):
            endpoint=192-shape[1] if shape==(4,4) else 6
            key=f'{shape[0]}x{shape[1]}_{policy}'
            output[key]={f'{col}/{row}':reachable(col,row,shape,endpoint,allow_tec,allow_vacant)
                         for col in cols for row in range(1,9)}
            print(key, sum(v is not None for v in output[key].values()),flush=True)
    (ROOT/'路径可达性.json').write_text(json.dumps(output,indent=2)+'\n')
