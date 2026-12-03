"""Build the six-column 10x horizontal-slot project from its bottom-drain sibling."""
import csv
import json
import math
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'projects/PTseq_SIRO16_A_10x_bottom_drain'
DEST = SOURCE.with_name('PTseq_SIRO16_A_10x_horizontal_waste_slot_v1')
OLD_MODEL = 'ChipArea_192_256_96_SIRO'
MODEL = OLD_MODEL + '_HorizontalWasteSlot_V1'
LEFT, RIGHT, TOP, BOTTOM = 40, 222, 186, 191
RADIUS = (BOTTOM - TOP) / 2
OLD_PORTS = {('ReagentWell', str(x), '189.5', '2', '2') for x in (53, 107, 161, 215)}
PACKET = re.compile(r'\((\d+),(\d+)\)\((\d+),(\d+)\)')
SCRIPT = 'PTseq_16_A.elab'


def make_layout():
    with (SOURCE / (OLD_MODEL + '.csv')).open(newline='') as f:
        header, *rows = csv.reader(f)
    kept = [row for row in rows if tuple(row) not in OLD_PORTS]
    assert len(rows) - len(kept) == len(OLD_PORTS)
    # Native viewer has no capsule primitive. Thin horizontal strips show
    # the aperture without registering extra sample, reagent or reaction wells.
    bands = []
    for i in range(20):
        y = TOP + i / 4
        dy = y + .125 - (TOP + RADIUS)
        inset = RADIUS - math.sqrt(RADIUS**2 - dy**2)
        bands.append(('WarnLine', f'{LEFT + inset:.4f}', y, f'{RIGHT-LEFT-2*inset:.4f}', .25))
    with (DEST / (MODEL + '.csv')).open('w', newline='') as f:
        csv.writer(f).writerows([header, *kept, *bands])
    return kept


def labels(s):
    return (s.replace('底边逐滴排出（计时测试）', '横向废液槽逐滴排出')
            .replace('废液原形逐格下行至底边，逐滴撤电（理想排液测试）', '废液前缘进入横槽首行后逐滴撤电')
            .replace('底边排废', '横槽排废'))


def build():
    DEST.mkdir(exist_ok=True)
    make_layout()
    base = json.loads((SOURCE / '底边排废计时对照.json').read_text())
    expected = {str(s['id']): s for s in base['sections']}
    xml = labels((SOURCE / SCRIPT).read_text()).replace(OLD_MODEL, MODEL)
    root = ET.fromstring(xml)
    for flow in root:
        fid = flow.get('ID')
        if fid not in expected:
            continue
        count = 0
        command = flow[-1]
        for item in command:
            parts = []
            for code in filter(None, item.get('RelayCode').split(';')):
                y, x, h, w = map(int, PACKET.fullmatch(code).groups())
                if y+h-1 >= TOP:
                    assert x == 46 and h == 4 and w in (3, 4)
                    assert LEFT + RADIUS <= x and x+w <= RIGHT-RADIUS
                    if y+h-1 > TOP:
                        continue
                    count += 1
                parts.append(code)
            item.set('RelayCode', ';'.join(parts))
        assert count == expected[fid]['packets'], (fid, count)
    ET.ElementTree(root).write(DEST / SCRIPT, encoding='utf-8')
    for name in ('main.elab', SCRIPT+'.layout', '手工加液顺序.csv', '手工吸液顺序.csv', '手工加液运行.html'):
        text = labels((SOURCE / name).read_text()).replace(OLD_MODEL, MODEL)
        if name.endswith('.html'):
            text = (text.replace('底边直接排液计时测试','六列 10× 横向废液槽')
                    .replace('前缘到达最后一行电极时，底边装置立即将其带离芯片','前缘进入横槽首行电极时，废液槽接收该滴')
                    .replace(' · ', '，').replace('·', '，'))
        (DEST / name).write_text(text)
    shutil.copyfile(SOURCE / 'main.elab.layout', DEST / 'main.elab.layout')
    project = ET.parse(SOURCE / (SOURCE.name+'.elabprj'))
    project.getroot().attrib.update(Target=DEST.name, ChipModel=MODEL, Description='六列10倍微缩横向废液槽 V1')
    project.write(DEST / (DEST.name+'.elabprj'), encoding='utf-8', xml_declaration=True)


if __name__ == '__main__':
    build()
