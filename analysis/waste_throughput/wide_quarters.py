"""Four-column geometry trial; keep the live column's reaction zones and magnet unchanged."""
import geom
import ops
import rigid
import wide_r05
import captured_channels as captured
import fixed_waste_collect as fixed
import waste_grid as waste

def geometry():
    geom.COLS = 4
    geom.physical_zone = lambda c,r:(10+60*(c-1),27+9*(r-1))
    geom.REACTION_WELLS = tuple((geom.physical_zone(c,r)[0]+dx-1,geom.physical_zone(c,r)[1]-2,2,2)
        for c in range(1,5) for r in range(1,17) for dx in (geom.S_DX,geom.B_DX))

def install(bd,label,overlap_return=False):
    geometry()
    # CH_W=4 is also the approved cut-reservation width. Leave it alone.
    # The 8-cell footprint travels between x=46 and the next well at x=70.
    for fid in bd.CASES[label]:
        _,volume=bd.EXPECTED[fid]
        bd.EXPECTED[fid]=(32,volume)
    def discharge(sink,scene,drop,channel_x):
        # Keep one grid of clearance at the existing F1 aperture.
        yield from rigid.go(drop,[('y',174),('x',44)])
        yield from rigid.go(drop,[('y',188)])
        assert drop.rect==(44,188,8,4) and geom.emit(drop.rect) in scene.relays[-1].codes
        sink.receipts.append(dict(packet=drop.name,key=id(drop),frame=scene.nsteps,rect=drop.rect,volume_ul=drop.vol))
        scene.remove(drop.name)
    bd.BottomSink.finish_path=discharge

    def ship(scene,items,parents,plans,index,gx,blobs,jobs):
        for side in (1,0):
            pieces=[(ln,pair[side]) for (ln,_),pair in zip(items,parents)]
            ops.move_rects(scene,{d.name:max(ln.X0,min(d.rect[0],ln.X0+28)) for ln,d in pieces})
            for ln,d in pieces:
                assert d.rect[2:]==(8,4)
                d.native_packet=True
                d.native_leaf_shape=(8,4)
            group=fixed.send(scene,pieces,gx,blobs,plans[index+1-side],jobs)
            waste._drain(scene,lambda:all(scene.drops.get(d.name) is not d or d.rect[0]>=gx for d in group))
        if not overlap_return:
            waste._drain(scene,lambda:not scene.waste_pool.items)
    def quarter(scene,items,branches,plans,start_round,gx,blobs,jobs,stage,expanded=False,entered=False):
        active=[(ln,d) for (ln,_),d in zip(items,branches)]
        if not entered: captured.enter(scene,active,stage)
        try:
            captured.shape(scene,active,16,4)
            pairs=captured.cut(scene,active)
            ship(scene,items,pairs,plans,start_round,gx,blobs,jobs)
            if stage=='C05':
                held=[(ln,d) for ln,_ in items for d in scene.drops.values()
                      if getattr(d,'captured_prep_row',None)==(ln.c,ln.r) and d.vol==3.08 and not getattr(d,'native_packet',False)]
                assert len(held)==len(items)
                ops.move_rects(scene,{d.name:ln.X0 for ln,d in held})
            waste._drain(scene,lambda:not scene.waste_pool.items)
            waste.flush(scene,blobs)
        finally:
            if not entered: captured.leave(scene)
    captured.quarter=quarter
    def first(scene,items,blobs,plans,jobs,gx):
        scene.r05_channel_expansion=True
        for ln,d in items:d.r05_prep_row=(ln.c,ln.r)
        try:
            halves=wide_r05.cut(scene,items,first=True)
            scene.aqueous_wait_gap=2
            held=[p[0] for p in halves]
            active=[(ln,p[1]) for (ln,_),p in zip(items,halves)]
            rigid.run(scene,[(d,rigid.go(d,[('x',ln.X0+16)])) for ln,d in active])
            captured.shape(scene,active,16,4)
            pairs=wide_r05.cut(scene,active)
            ship(scene,items,pairs,plans,0,gx,blobs,jobs)
            ops.move_rects(scene,{d.name:ln.X0 for (ln,_),d in zip(items,held)})
            waste._drain(scene,lambda:not scene.waste_pool.items)
            waste.flush(scene,blobs)
            return held
        finally:
            scene.r05_channel_expansion=False
            for d in scene.drops.values():d.__dict__.pop('r05_prep_row',None)
    wide_r05.first_half=first
