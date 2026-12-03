"""Export the chip-coordinate drawing. DXF uses mm, origin at lower left (+Y up)."""
import csv
import ezdxf
from horizontal_waste_slot import SOURCE, DEST, MODEL, OLD_MODEL, OLD_PORTS, LEFT, RIGHT, TOP, BOTTOM

NAME = 'SIRO96_6Col_HorizontalWasteSlot_V1'
PITCH = .5


def export():
    doc = ezdxf.new('R2010')
    doc.units = 4   # $INSUNITS: millimetres
    model = doc.modelspace()
    layers = {'GridBoundary':7,'Tec':3,'Magnet':6,'Rec':8,'ReagentWell':5,'WarnLine':2,'WasteSlot':1}
    for name,color in layers.items():
        doc.layers.add(name,color=color)
    def rect(layer,x,y,w,h):
        model.add_lwpolyline([(x,y),(x+w,y),(x+w,y-h),(x,y-h)],close=True,dxfattribs={'layer':layer})
    rect('GridBoundary',0,96,128,96)
    with (SOURCE / (OLD_MODEL+'.csv')).open() as f:
        for typ,x,y,w,h in list(csv.reader(f))[1:]:
            if (typ,x,y,w,h) in OLD_PORTS:
                continue
            x,y,w,h = [float(v)*PITCH for v in (x,y,w,h)]
            y=96-y
            if typ in ('ReagentWell','Magnet'):
                assert w==h
                model.add_circle((x+w/2,y-h/2),w/2,dxfattribs={'layer':typ})
            else:
                rect(typ,x,y,w,h)
    radius = (BOTTOM-TOP)*PITCH/2
    y = 96-(TOP+BOTTOM)*PITCH/2
    left = LEFT*PITCH+radius
    right = RIGHT*PITCH-radius
    # Two straight segments and two tangent semicircles form one closed cut contour.
    model.add_lwpolyline([(left,y-radius,0),(right,y-radius,1),
                          (right,y+radius,0),(left,y+radius,1)],format='xyb',
                         close=True,dxfattribs={'layer':'WasteSlot'})
    doc.saveas(DEST / (NAME+'.dxf'))
    readback=ezdxf.readfile(DEST/(NAME+'.dxf'))
    assert not readback.audit().has_errors
    slot,=readback.modelspace().query('LWPOLYLINE[layer=="WasteSlot"]')
    assert slot.closed and list(slot.get_points('b'))==[(0.,),(1.,),(0.,),(1.,)]
    assert len(readback.modelspace().query('CIRCLE[layer=="ReagentWell"]'))==212


if __name__=='__main__':
    export()
