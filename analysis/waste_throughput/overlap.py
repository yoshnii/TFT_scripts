"""Overlay the drain tail on the next cut only after a stable native handoff.
One-second resolution is exact for the tested electrode records.
"""
from scene import _gap
from waste_recovery import boxes

def timeline(flow):
    result=[]
    for frame in flow.iter('RelayItem'):
        ms=int(frame.get('Duration'))
        assert ms%1000==0
        settings=tuple(frame.get(k) for k in ('Amp','WaveForm','Freq'))
        result.extend([(settings,frozenset(boxes(frame.get('RelayCode',''))))]*(ms//1000))
    assert len(result)==int(flow.get('Timeout'))
    return result

def drain_overlap(first,second,wide):
    a,b=timeline(first),timeline(second)
    anchors=a[-1][1]
    assert anchors
    tail=[]
    for settings,rects in reversed(a):
        movers=rects-anchors
        if not anchors<=rects or any(x<44 or (w,h)!=((8,4) if wide else (4,4)) for x,y,w,h in movers):
            break
        tail.append((settings,movers))
    tail.reverse()
    for saving in range(min(len(tail)-1,len(b)),0,-1):
        if not any(movers for _,movers in tail[-saving:]):
            continue
        valid=True
        for (settings,movers),(settings_b,rects) in zip(tail[-saving:],b[:saving]):
            if settings!=settings_b or any(_gap(m,n)<6 for m in movers for n in rects):
                valid=False;break
        if valid:
            return dict(saved=saving,tail=len(tail),first_alone=len(a)-saving,joint=len(a)+len(b)-saving)
    return dict(saved=0,tail=len(tail),first_alone=len(a),joint=len(a)+len(b))
