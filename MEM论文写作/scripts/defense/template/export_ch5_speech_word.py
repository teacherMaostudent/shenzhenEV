from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET
import re

source = Path('defense/答辩演讲稿-第五章突出版.md')
lines = source.read_text(encoding='utf-8-sig').splitlines()
entries = [('SpeechTitle', lines[0][2:], ''), ('Normal', lines[2].replace('`', ''), ''),
           ('Summary', lines[4].replace('**', ''), ''), ('Heading1', '主讲', '')]
backup = False
count = scheduled = 0
for line in lines[5:]:
    if not line.strip():
        continue
    if line.startswith('## '):
        if '问答备查' in line and not backup:
            entries.append(('Heading1', '问答备查', '<w:pageBreakBefore/>'))
            backup = True
        scheduled += bool(re.search(r'累计 \d+:\d{2}', line))
        entries.append(('Heading2', line[3:], ''))
        count += 1
    else:
        entries.append(('Normal', line, ''))
assert count == 45 and scheduled == 26 and backup is True

w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
r = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
pr = 'http://schemas.openxmlformats.org/package/2006/relationships'
ct = 'http://schemas.openxmlformats.org/package/2006/content-types'
xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
paras = ''.join(f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{extra}</w:pPr>'
                f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'
                for style, text, extra in entries)

def style(id, name, size, color, spacing, *, heading=None, bold=False, default=False):
    attrs = ' w:default="1"' if default else ''
    base = '' if default else '<w:basedOn w:val="Normal"/>'
    next_style = '' if default else '<w:next w:val="Normal"/>'
    outline = '' if heading is None else f'<w:outlineLvl w:val="{heading}"/>'
    keep_next = '<w:keepNext/>' if id != 'Normal' else ''
    emphasis = '<w:b/>' if bold else ''
    cjk = '宋体' if default else '微软雅黑'
    return (f'<w:style w:type="paragraph" w:styleId="{id}"{attrs}>'
            f'<w:name w:val="{name}"/>{base}{next_style}<w:qFormat/>'
            f'<w:pPr>{keep_next}<w:keepLines/><w:spacing w:before="{spacing[0]}" '
            f'w:after="{spacing[1]}" w:line="{spacing[2]}" w:lineRule="auto"/>{outline}</w:pPr>'
            f'<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="{cjk}"/>'
            f'{emphasis}<w:color w:val="{color}"/><w:sz w:val="{size}"/></w:rPr></w:style>')

styles = ''.join((
    style('Normal', 'Normal', 24, '202820', (0, 150, 315), default=True),
    style('SpeechTitle', 'Speech Title', 44, '2B4623', (0, 210, 275), bold=True),
    style('Summary', 'Speaking Time', 24, '2B4623', (0, 180, 300), bold=True),
    style('Heading1', 'heading 1', 34, '2B4623', (180, 140, 275), heading=0, bold=True),
    style('Heading2', 'heading 2', 27, '2B4623', (170, 85, 275), heading=1, bold=True),
))
parts = {
    '[Content_Types].xml': f'<Types xmlns="{ct}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/></Types>',
    '_rels/.rels': f'<Relationships xmlns="{pr}"><Relationship Id="rId1" Type="{r}/officeDocument" Target="word/document.xml"/></Relationships>',
    'word/_rels/document.xml.rels': f'<Relationships xmlns="{pr}"><Relationship Id="rId1" Type="{r}/styles" Target="styles.xml"/>'
        f'<Relationship Id="rId2" Type="{r}/footer" Target="footer1.xml"/></Relationships>',
    'word/document.xml': f'<w:document xmlns:w="{w}" xmlns:r="{r}"><w:body>{paras}'
        '<w:sectPr><w:footerReference w:type="default" r:id="rId2"/>'
        '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1247" w:bottom="1134" '
        'w:left="1247" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr></w:body></w:document>',
    'word/styles.xml': f'<w:styles xmlns:w="{w}">{styles}</w:styles>',
    'word/footer1.xml': f'<w:ftr xmlns:w="{w}"><w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
        '<w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>',
}
for data in parts.values():
    ET.fromstring(data)
out = source.with_suffix('.docx')
assert not out.exists(), out
with ZipFile(out, 'x', ZIP_DEFLATED) as doc:
    for name, data in parts.items():
        doc.writestr(name, xml + data)
with ZipFile(out) as doc:
    assert doc.testzip() is None
    tree = ET.fromstring(doc.read('word/document.xml'))
    paragraphs = tree.findall(f'./{{{w}}}body/{{{w}}}p')
    assert [''.join(t.text or '' for t in p.iter(f'{{{w}}}t')) for p in paragraphs] == [text for _, text, _ in entries]
print(f'Validated DOCX: {count} slide notes, {scheduled} speaking slides, {out.stat().st_size} bytes')
