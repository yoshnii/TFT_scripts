"""Read back the experimental electrode commands, independent of simulator receipts."""
import csv
import json
import unittest
import xml.etree.ElementTree as ET

from bottom_drain_timing import EXPECTED, MAIN, TEST, SCRIPT
from geom import GRID_H
from waste_grid import TRANSPORT_Y
from waste_recovery import boxes


class BottomDrainExport(unittest.TestCase):
    def test_native_last_row_arrivals_and_handoff(self):
        base=ET.parse(MAIN/SCRIPT).getroot()
        test=ET.parse(TEST/SCRIPT).getroot()
        native={f.get('ID'):f for f in base}
        removed={'A01','A07','R01','R07','R12','R17','B01','B06','B10','B14','C01','C07','C10','C13','C16'}
        changed={'A02','A08','A09','A10','R02','R08','R13','R18','B02','B07','B09','B11','B13','B15','B16','C02','C08','C11','C14','C17'}
        self.assertEqual([f.get('ID') for f in base if f.get('Name').split()[0] not in removed],[f.get('ID') for f in test])
        for after in test:
            before=native[after.get('ID')]
            fid=int(after.get('ID'))
            if fid not in EXPECTED:
                if fid==51001:
                    self.assertEqual([ET.tostring(c) for c in before],[ET.tostring(c) for c in after])
                elif after.get('Name').split()[0] not in changed:
                    self.assertEqual(ET.tostring(before).strip(),ET.tostring(after).strip())
                continue
            count=0
            on_edge=False
            for relay in after[-1]:
                rects=boxes(relay.get('RelayCode',''))
                bottom=[r for r in rects if r[1]>=TRANSPORT_Y]
                self.assertTrue(all(x==46 and (w,h)==((3,4) if fid==50004 else (4,4))
                                    for x,y,w,h in bottom))
                at_edge=any(y+h==GRID_H for x,y,w,h in bottom)
                count+=int(at_edge and not on_edge)
                on_edge=at_edge
            self.assertFalse(on_edge)
            self.assertEqual(count,EXPECTED[fid][0])
            self.assertEqual(set(before[-1][-1].get('RelayCode').split(';')),
                             set(after[-1][-1].get('RelayCode').split(';')))

    def test_project_timing_and_product_recovery(self):
        report=json.loads((TEST/'底边排废计时对照.json').read_text())
        main=ET.parse(TEST/'main.elab').getroot()
        flows=ET.parse(TEST/main[0].get('Include')).getroot()
        duration=sum(int(f.get('Timeout'))*int(f.get('Repeats')) for f in flows)
        self.assertEqual(int(main[0].get('Timeout')),duration)
        self.assertEqual(report['main_seconds']-duration,report['combined_saved_seconds'])
        self.assertEqual(report['main_seconds']-report['original_bottom_drain_seconds'],report['saved_seconds'])
        self.assertEqual(report['original_bottom_drain_seconds']-duration,report['direct_loading']['saved_seconds'])
        with (TEST/'手工吸液顺序.csv').open(encoding='utf-8-sig',newline='') as fp:
            recovery=list(csv.reader(fp))[1:]
        self.assertEqual([r[2].split()[0] for r in recovery],['R11','R16','C09','C12'])

    def test_loading_frames_quantities_and_dependencies(self):
        from direct_loading import rows
        fs=list(ET.parse(TEST/SCRIPT).getroot())
        by={f.get('ID'):f for f in fs}
        src={f.get('ID'):f for f in ET.parse(MAIN/SCRIPT).getroot()}
        self.assertEqual(fs[0][0][0].attrib,src['1002'][-1][-1].attrib)
        load=rows(TEST/'手工加液顺序.csv')[1:]
        original=rows(MAIN/'手工加液顺序.csv')[1:]
        self.assertEqual([r[4:10] for r in load],[r[4:10] for r in original])
        self.assertEqual(len(load),17)
        for row,old in zip(load,original):
            flow=by[row[1]]
            self.assertEqual((flow[0].get('ID'),len(flow[0])),(row[3],1))
            self.assertEqual(row[2],flow.get('Name'))
            self.assertEqual(row[-1],by[row[-2]].get('Name'))
            if row[1] in ('1002','3002'):
                self.assertEqual(len(flow),1)
                self.assertEqual(flow[0][0].attrib,src[row[1]][-1][-1].attrib)
            else:
                self.assertEqual(flow[0][0].attrib,src[old[-2]][0][0].attrib)
                self.assertEqual(flow[1].get('PreTask'),flow[0].get('ID')+',FS')
                if row[1]!='50001':
                    prior=src[old[-2]][0]
                    frames=[flow[0][0],*flow[1]]
                    self.assertEqual([{k:v for k,v in r.attrib.items() if k!='ItemID'} for r in frames],
                                     [{k:v for k,v in r.attrib.items() if k!='ItemID'} for r in prior])
        all_ids=[o.get('ID') for f in fs for o in (f,*f)]
        self.assertEqual(len(all_ids),len(set(all_ids)))
        drawing=ET.parse(TEST/(SCRIPT+'.layout'))
        layout=drawing.findall('Flow')
        self.assertEqual([(e.get('StartID'),e.get('EndID')) for e in drawing.findall('Arrow')],list(zip(list(by),list(by)[1:])))
        self.assertEqual(len({f.get('Position') for f in layout}),len(fs))
        self.assertEqual([[o.get('ID') for o in (f,*f)] for f in layout],[[o.get('ID') for o in (f,*f)] for f in fs])
        for f in fs:
            ids={c.get('ID') for c in f}
            for c in f:self.assertIn(c.get('PreTask').split(',')[0],ids|{'-1'})
        for r in rows(TEST/'手工吸液顺序.csv')[1:]:
            self.assertEqual(by[r[-2]].get('Name'),r[-1])
        for before,nxt in [('1030','50002'),('3022','50005'),('3034','50006'),('3045','50007')]:
            prior=src[before];bridge=by[before][-1];after=by[nxt][0][0]
            self.assertEqual(bridge.get('PreTask').split(',')[1],'FS')
            self.assertIn(bridge.get('PreTask').split(',')[0],prior.get('SyncEndingCmdList').split(','))
            def host_positions(relay):
                return sorted(r for r in boxes(relay.get('RelayCode')) if r[1]>=23)
            last=[c for c in prior if c.get('Component')=='HighVoltage'][-1][-1]
            positions=host_positions(last)
            for frame in (bridge[0],after):
                positions=[(x+1,y,w,h) for x,y,w,h in positions]
                self.assertEqual(positions,host_positions(frame))

    def test_a08_dual_delivery_and_a09_handoff(self):
        source=ET.parse(MAIN/SCRIPT).getroot()
        native=ET.parse(TEST/SCRIPT).getroot()
        a08=native.find("Flow[@ID='50001']")
        times=[int(r.get('Duration')) for r in a08.iter('RelayItem')]
        self.assertEqual(sum(times),637000)
        channels=[]
        for frame in a08.iter('RelayItem'):
            rc=boxes(frame.get('RelayCode'))
            self.assertTrue(all(x+w<=50 for x,y,w,h in rc if y+h>23))
            channels.append([x for x,y,w,h in rc if y>=23 and x in (6,46) and (w,h)==(4,5)])
        self.assertEqual(max(map(len,channels)),12)
        self.assertEqual(sum(ms for ms,xx in zip(times,channels) if set(xx)=={6,46}),284000)
        a09=native.find("Flow[@ID='1026']");before=source.find("Flow[@ID='1026']")
        previous=sorted(boxes(a08[-1][-1].get('RelayCode')),key=lambda b:b[1])
        for r in a09[0]:
            current=sorted(boxes(r.get('RelayCode')),key=lambda b:b[1])
            self.assertEqual(len(current),16)
            self.assertTrue(all((y,w,h)==(yy,ww,hh) and 0<=x-xx<=1 for (x,y,w,h),(xx,yy,ww,hh) in zip(previous,current)))
            previous=current
        self.assertEqual([ET.tostring(c) for c in a09[1:]],[ET.tostring(c) for c in before[1:]])
