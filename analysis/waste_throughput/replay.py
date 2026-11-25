"""Read-only counterfactual replay of a named source checkout. Variants never write project XML."""
import argparse
import inspect
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("label", choices=["R05", "C05"])
parser.add_argument("variant", help="base or + joined: cut, gap, refill, serial")
args = parser.parse_args()
sys.path.insert(0, str(args.source.resolve() / "generator"))
import bottom_drain_timing as bd
import captured_channels as captured
import wide_r05 as wide
import native_packets
import transport_spacing as spacing
import fixed_waste_collect as fixed
import waste_grid

switches = set(args.variant.split("+"))
assert switches <= {"base","cut","gap","refill","serial","early","wide","meter",
                    "gap5","layout","return","inside4","inside5"}
sources = {}
def adapt(module, function, before, after):
    key = (module, function)
    source = sources[key] if key in sources else inspect.getsource(getattr(module, function))
    assert source.count(before) == 1
    sources[key] = source.replace(before, after)
    exec(sources[key], module.__dict__)

stats = []
for mod in (wide, captured):
    def part(scene, *pos, **kw):
        if "cut" in switches:
            kw["frame_ms"] = [1000] * len(kw["frame_ms"])
        stats.append((len(pos[0]), sum(kw["frame_ms"])))
        return native_packets.partition(scene, *pos, **kw)
    mod.partition = part

if {"gap","gap5"} & switches:
    target_gap = 5 if "gap5" in switches else 4
    native_required = spacing.required
    def required(scene, a, ra, b, rb):
        gap = native_required(scene, a, ra, b, rb)
        if all(getattr(x, "continuous_waste_exit", False) for x in (a,b)):
            return min(gap, target_gap)
        return gap
    spacing.required = required
    spacing.TRAIN_GAP = min(spacing.TRAIN_GAP, target_gap)
    adapt(spacing,"queue_exit","else 6\n                if q.rect", f"else {target_gap}\n                if q.rect")
    adapt(spacing,"queue_exit","stage=gx-6-d.rect[2]", f"stage=gx-{target_gap}-d.rect[2]")

if {"inside4","inside5"} & switches:
    original_required=spacing.required
    limit=4 if "inside4" in switches else 5
    def corridor_only(scene,a,ra,b,rb):
        value=original_required(scene,a,ra,b,rb)
        gx=getattr(scene,"batch_channel_x",None)
        if (gx is not None and ra[0]==rb[0]==gx and min(ra[1],rb[1])>=23
                and max(ra[1]+ra[3],rb[1]+rb[3])<=171
                and all(getattr(d,"continuous_waste_exit",False) for d in (a,b))):
            return min(value,limit)
        return value
    spacing.required=corridor_only

if "serial" in switches:
    old_send = fixed.send
    def send(scene, *pos, **kw):
        if getattr(scene,"waste_pool",None):
            waste_grid._drain(scene,lambda:not scene.waste_pool.items)
        return old_send(scene,*pos,**kw)
    fixed.send = send

if "refill" in switches:
    # Release the waiting sibling train without a whole-column door barrier.
    # The second train still uses the original per-packet collision admission.
    for module,func in [(wide,"_first_half"),(captured,"quarter")]:
        before="W._drain(S,lambda:all(S.drops.get(d.name) is not d or d.rect[0]>=gx for d in tiles))"
        adapt(module,func,before,"if index % 2: "+before)

if "early" in switches:
    # Re-use the released lower band as soon as all moving rectangles have
    # cleared the last reaction row, instead of waiting to reach Y172.
    for module,func in [(wide,"_first_half"),(captured,"quarter")]:
        adapt(module,func,"d.rect[1]>=172 for d in sent", "d.rect[1]>=168 for d in sent")

if "wide" in switches :
    from wide_quarters import install
    install(bd, args.label, "return" in switches)

if "wide" in switches :
    native_in_channel=spacing.in_channel
    def in_channel(scene,r):
        if r[2]==8:
            gx=getattr(scene,"batch_channel_x",None)
            return gx is not None and gx-14<=r[0] and r[0]+8<=gx+8 and r[1]>=23 and r[1]+r[3]<=171
        return native_in_channel(scene,r)
    spacing.in_channel=in_channel

if "meter" in switches :
    adapt(spacing,"queue_exit","inset=strict_six and d.rect[0]<=gx-6-d.rect[2]-3","inset=False")
if "layout" in switches:
    from wide_quarters import geometry
    geometry()
output, info = bd.simulate(args.label,"edge")
reference = ET.parse(bd.TEST / bd.SCRIPT).getroot()
for fid, flow in output.items():
    previous = next(f for f in reference if int(f.get("ID")) == fid)
    if switches == {"base"}:
        for cmd, old in zip(flow, previous, strict=True):
            assert [r.attrib for r in cmd] == [r.attrib for r in old]
if "wide" in switches:
    from projection import check_four_waste
    projection = {fid:check_four_waste(f) for fid,f in output.items()}
else:
    projection = {}
from overlap import drain_overlap
overlap=drain_overlap(*output.values(),wide="wide" in switches)
print(json.dumps(dict(overlap=overlap,projection=projection,label=args.label,variant=args.variant,timings=info["timings"],
                      cut_calls=stats),ensure_ascii=False))
