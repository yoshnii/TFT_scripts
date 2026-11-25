"""Conservative shared bottom-band reservation within one native section."""
from six_column_schedule import frames

def band(flow):
    t=[item for c in flow for item in frames(c)]
    active=[i for i,(_,rects) in enumerate(t) if any(y+h>172 for x,y,w,h in rects)]
    assert active
    return min(len(t),active[-1]+2)-active[0]  # includes the withdrawal frame
