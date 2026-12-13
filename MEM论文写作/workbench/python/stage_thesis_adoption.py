"""Build and validate a candidate manuscript for adoption or rollback."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_thesis import FLOAT, LABEL, MANUSCRIPT, compile_thesis, write
from render_thesis_delivery import ITEMS


def target_float(text, label):
    matches = [match for match in FLOAT.finditer(text) if label in LABEL.findall(match[0])]
    if len(matches) != 1:
        raise ValueError(f'预期找到唯一图表标签：{label}')
    return matches[0]


def adoption(package, directory, original, parameters, relative):
    label = parameters['label']
    package_bytes = package.read_bytes()
    if hashlib.sha256(package_bytes).hexdigest() != parameters['previewSha256']:
        raise ValueError('交付源文件包已变更，请重新审核')
    with ZipFile(io.BytesIO(package_bytes)) as archive:
        source = json.loads(archive.read('thesis-delivery-source.json'))
        fragment = archive.read('item.tex').decode('utf-8')
    if (source['label'], source['manuscript'], source['manuscriptSha256']) != (
            label, relative, parameters['baseSha256']):
        raise ValueError('交付来源与审核内容不匹配')
    text = original.decode('utf-8')
    current = target_float(text, label)
    proposed = target_float(fragment, label)
    if current[1] != proposed[1] or LABEL.findall(proposed[0]) != [label]:
        raise ValueError('待纳入图表的类型或标签不匹配')
    opening, rest = proposed[0].split('\n', 1)
    provenance = f'% Workbench adoption: {directory.name}; source run: {source["sourceRun"]}; preview: {parameters["previewRun"]}'
    updated = '\n'.join((opening, provenance, rest))
    if '\r\n' in current[0]:
        updated = updated.replace('\n', '\r\n')
    candidate = (text[:current.start()] + updated + text[current.end():]).encode('utf-8')
    return candidate, {key: source[key] for key in ('sourceRun', 'sourceFiles', 'archiveSha256')}


def main(source, directory):
    parameters = json.loads((directory / 'parameters.json').read_text(encoding='utf-8'))
    relative = ITEMS[parameters['label']][1]
    rollback = parameters['mode'] == 'rollback'
    scratch = directory / 'render-build'
    scratch.mkdir()
    stage = scratch / 'thesis'
    shutil.copytree(MANUSCRIPT, stage, ignore=shutil.ignore_patterns('.build'))
    target = stage / relative
    original = target.read_bytes()
    if hashlib.sha256(original).hexdigest() != parameters['baseSha256']:
        raise ValueError('当前主稿与当次纳入版本不一致，无法回滚' if rollback else '正式主稿已变更，请重新生成预览并审核')
    if rollback:
        candidate = source.read_bytes()
        if hashlib.sha256(candidate).hexdigest() != parameters['restoreSha256']:
            raise ValueError('原纳入备份指纹不匹配')
        target_float(candidate.decode('utf-8'), parameters['label'])
        evidence = {}
    else:
        candidate, evidence = adoption(source, directory, original, parameters, relative)
    target.write_bytes(candidate)
    compile_thesis(stage, strict=True)
    output = directory / 'artifacts'
    (output / 'previous.tex').write_bytes(original)
    shutil.copyfile(target, output / 'updated.tex')
    shutil.copyfile(stage / 'thesis.pdf', output / 'reviewed-thesis.pdf')
    audit_name = 'rollback-audit.json' if rollback else 'adoption-audit.json'
    write(output / audit_name, json.dumps({
        **parameters, **evidence, 'manuscript': relative,
        'updatedSha256': hashlib.sha256(target.read_bytes()).hexdigest(),
    }, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
