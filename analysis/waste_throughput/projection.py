"""Simultaneous mirror projection; check inter-column spacing, well/rim clearances and bounds."""
from waste_recovery import boxes
import geom
from scene import _gap

def check_four_waste(flow):
    minimum=256
    frames=0
    local_holes=[(10+dx-1,27+9*r-2,2,2) for r in range(16) for dx in (geom.S_DX,geom.B_DX)]
    def tile(rect,index):
        x,y,w,h=rect
        return (120*(index//2)+(x if index%2==0 else 116-x-w),y,w,h)
    holes=[tile(h,k) for h in local_holes for k in range(4)]
    tested=set()
    for frame in flow.iter('RelayItem'):
        rects=boxes(frame.get('RelayCode',''))
        if not rects:continue
        frames+=1
        banks=[[tile(r,k) for r in rects] for k in range(4)]
        for k,bank in enumerate(banks):
            for r in bank:
                if r in tested:continue
                x,y,w,h=r
                assert x>=0 and x+w<=256 and y>=0 and y+h<=192
                assert geom.keep_out_ok(r)
                assert all(geom.well_gap(r,hole)>=1 for hole in holes+list(geom.EDGE_WELLS))
                tested.add(r)
        for a,b in zip(banks,banks[1:]):
            # When all rectangles project onto disjoint x intervals, this
            # conservative horizontal gap is enough regardless of y.
            dx=min(r[0] for r in b)-max(r[0]+r[2] for r in a)
            clearance=dx if dx>=6 else min(_gap(r,s) for r in a for s in b)
            minimum=min(minimum,clearance)
            assert clearance>=6,(flow.get('Name'),clearance)
    return dict(nonempty_frames=frames,minimum_clearance_at_least=minimum)
