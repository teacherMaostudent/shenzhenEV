import fs from 'node:fs';
import path from 'node:path';

export const diagrams = [
  'fig-intro-technical-route.tex', 'fig-literature-taxonomy.tex',
  'fig-stgnn-wma-architecture.tex', 'fig-literature-process-flow.tex',
  'fig-urbanev-01-system-architecture.tex', 'fig-urbanev-02-data-lineage.tex',
  'fig-urbanev-07-dynamic-loop.tex', 'fig-urbanev-16-dynamic-error.tex',
  'fig-urbanev-17-evidence-chain.tex',
];
const destination = process.argv[2] || 'tmp/diagram-layout-20261118/after';
fs.mkdirSync(destination,{recursive:true});
const header = String.raw`\documentclass[UTF8,fontset=windows]{ctexart}
\usepackage[a4paper,textwidth=15.2cm,textheight=24cm,centering]{geometry}
\usepackage{tikz,graphicx,caption,amsmath,array}
\usetikzlibrary{arrows.meta,positioning,calc,fit,backgrounds}
\newcommand{\njufigfont}{\fangsong\rmfamily\zihao{5}}
\tikzset{njuarrow/.style={-{Stealth[length=2mm,width=1.6mm]},line width=.5pt}}
\captionsetup{font=small,labelsep=quad}
\pagestyle{empty}
\begin{document}
`;
const bodies = diagrams.map((name,i)=>String.raw`\noindent{\small ${i+1}. \texttt{${name.replaceAll('_',String.raw`\_`)}}}\par\vspace{5mm}
`+fs.readFileSync(path.join('figures',name),'utf8').replace(/^\uFEFF/,'').replaceAll(String.raw`\begin{figure}[htbp]`,String.raw`\begin{figure}[!ht]`)+String.raw`\clearpage`+'\n');
fs.writeFileSync(path.join(destination,'diagrams.tex'), header+bodies.join('\n')+String.raw`\end{document}`+'\n');
fs.writeFileSync(path.join(destination,'index.json'), JSON.stringify(diagrams,null,2)+'\n');
console.log(destination);
