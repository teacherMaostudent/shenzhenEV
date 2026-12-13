#!/usr/bin/env python
# Part 2: add 3 section dividers (copies of slide3), reorder slides, drop slide19
# (template usage notes), rezip into final pptx.
import re, os, io, sys, shutil, zipfile
from xml.sax.saxutils import escape

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'tmp', 'ppt-template'))
EX = os.path.join(ROOT, 'extracted')
SLIDES = os.path.join(EX, 'ppt', 'slides')

def read(p):
    return open(p, encoding='utf-8').read()

def write(p, s):
    open(p, 'w', encoding='utf-8', newline='').write(s)

# ---- 1. create divider slides 20,21,22 from slide3 ----
s3 = read(os.path.join(SLIDES, 'slide3.xml'))
# strip custData (tag references) so we don't need tag rels
s3_clean = re.sub(r'<p:custDataLst>.*?</p:custDataLst>', '', s3, flags=re.S)

DIVIDERS = [
    (20, '02', '数据与多关系图构建'),
    (21, '03', 'ST-GNN+WMA 融合预测'),
    (22, '04', '选址优化与实验结论'),
]
for n, num, title in DIVIDERS:
    s = s3_clean
    # replace first run '01' with the section number, second run title
    idx = s.find('<a:t>01</a:t>')
    s = s[:idx] + '<a:t>%s</a:t>' % num + s[idx + len('<a:t>01</a:t>'):]
    idx = s.find('<a:t>单击此处添加标题</a:t>')
    if idx < 0:
        raise SystemExit('divider title placeholder missing')
    s = s[:idx] + '<a:t>%s</a:t>' % escape(title) + s[idx + len('<a:t>单击此处添加标题</a:t>'):]
    # fix shape ids inside copy to avoid duplicates within same slide (they can repeat across slides; ok)
    write(os.path.join(SLIDES, 'slide%d.xml' % n), s)
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout3.xml"/>'
            '</Relationships>')
    write(os.path.join(SLIDES, '_rels', 'slide%d.xml.rels' % n), rels)

# ---- 2. drop slide19 (template notes) ----
for f in ['slide19.xml', os.path.join('_rels', 'slide19.xml.rels')]:
    p = os.path.join(SLIDES, f)
    if os.path.exists(p):
        os.remove(p)

# ---- 3. presentation.xml.rels: remove slide19 rel, add slide20-22 ----
prels_path = os.path.join(EX, 'ppt', '_rels', 'presentation.xml.rels')
prels = read(prels_path)
prels = re.sub(r'<Relationship Id="rId20" [^>]*slide19\.xml"/>', '', prels)
NS_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
add = ''.join(
    '<Relationship Id="rId%d" Type="%s/slide" Target="slides/slide%d.xml"/>' % (rid, NS_R, n)
    for rid, n in [(26, 20), (27, 21), (28, 22)])
prels = prels.replace('</Relationships>', add + '</Relationships>')
write(prels_path, prels)

# ---- 4. presentation.xml: rebuild sldIdLst in the desired order ----
pres_path = os.path.join(EX, 'ppt', 'presentation.xml')
pres = read(pres_path)
# slide file -> rId map from rels
rid_of = dict(re.findall(r'<Relationship Id="(rId\d+)"[^>]*Target="slides/(slide\d+)\.xml"/>', prels))
# invert
file_rid = {v: k for k, v in rid_of.items()}
# existing sldId ids (for id numbering reuse)
old_ids = re.findall(r'<p:sldId id="(\d+)" r:id="rId\d+"/>', pres)
next_id = max(int(i) for i in old_ids) + 1

ORDER = ['slide1', 'slide2', 'slide3', 'slide4', 'slide5',
         'slide20', 'slide6', 'slide7',
         'slide21', 'slide8', 'slide9',
         'slide22', 'slide10', 'slide11', 'slide12', 'slide13', 'slide14', 'slide15', 'slide16',
         'slide17', 'slide18']
entries = []
used = set()
for f in ORDER:
    rid = file_rid[f]
    if rid in used:
        # duplicate rId: not allowed. For repeated slide3 usage we instead
        # create distinct sldIds pointing to distinct slides; slide3 used once here.
        raise SystemExit('duplicate rId in order: %s' % rid)
    used.add(rid)
    entries.append((rid, None))

# assign ids: keep existing mapping where possible
new_lst = []
id_counter = next_id
for f in ORDER:
    rid = file_rid[f]
    new_lst.append((id_counter, rid))
    id_counter += 1

lst_xml = '<p:sldIdLst>' + ''.join(
    '<p:sldId id="%d" r:id="%s"/>' % (i, r) for i, r in new_lst) + '</p:sldIdLst>'
pres = re.sub(r'<p:sldIdLst>.*?</p:sldIdLst>', lst_xml, pres, flags=re.S)
write(pres_path, pres)

# ---- 5. [Content_Types].xml: add slide20-22, remove slide19 ----
ct_path = os.path.join(EX, '[Content_Types].xml')
ct = read(ct_path)
ct = ct.replace(
    '<Override PartName="/ppt/slides/slide19.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>',
    '')
add_ct = ''.join(
    '<Override PartName="/ppt/slides/slide%d.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>' % n
    for n in (20, 21, 22))
ct = ct.replace('</Types>', add_ct + '</Types>')
write(ct_path, ct)

# ---- 6. validate every slide xml parses ----
import xml.dom.minidom
for n in list(range(1, 23)):
    p = os.path.join(SLIDES, 'slide%d.xml' % n)
    if not os.path.exists(p):
        continue
    xml.dom.minidom.parse(p)  # raises on error
print('all slide XML well-formed')

# ---- 7. rezip ----
out = os.path.join(ROOT, '..', '..', '答辩PPT-张解放-STGNN-WMA.pptx')
out = os.path.normpath(out)
if os.path.exists(out):
    os.remove(out)
zf = zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED)
# content types first
zf.write(os.path.join(EX, '[Content_Types].xml'), '[Content_Types].xml')
for dirpath, dirnames, filenames in os.walk(EX):
    for fn in sorted(filenames):
        full = os.path.join(dirpath, fn)
        rel = os.path.relpath(full, EX).replace(os.sep, '/')
        if rel == '[Content_Types].xml':
            continue
        zf.write(full, rel)
zf.close()
print('written:', out, os.path.getsize(out), 'bytes')
