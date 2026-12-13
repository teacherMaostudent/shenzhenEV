import re, glob, os, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
out = []
for f in sorted(glob.glob('ppt/slides/slide*.xml'), key=lambda x: int(re.search(r'slide(\d+)', x).group(1))):
    xml = open(f, encoding='utf-8').read()
    texts = re.findall(r'<a:t>([^<]*)</a:t>', xml)
    joined = ' | '.join(t for t in texts if t.strip())
    out.append(os.path.basename(f) + ' :: ' + joined)
open('../slides-text.txt', 'w', encoding='utf-8').write('\n'.join(out))
print('written', len(out), 'slides')
