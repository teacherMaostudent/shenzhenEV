import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { sanitizeBibTexForBiber } from '../thesis/export-latex.mjs';

// Prepare a bibliography candidate for review without replacing manuscript-only entries.
const root = fileURLToPath(new URL('../../', import.meta.url));
const input = path.join(root, 'raw/notes/references.bib');
const candidate = sanitizeBibTexForBiber(fs.readFileSync(input, 'utf8'));
const logs = path.join(root, 'logs');
fs.mkdirSync(logs, {recursive: true});
const stage = fs.mkdtempSync(path.join(logs, 'reference-refresh-'));
const output = path.join(stage, 'references-candidate.bib');
fs.writeFileSync(output, candidate, {encoding: 'utf8', flag: 'wx'});
console.log(`Bibliography candidate: ${output}`);
console.log('Review and merge intended changes; the raw export and official bibliography were not modified.');
