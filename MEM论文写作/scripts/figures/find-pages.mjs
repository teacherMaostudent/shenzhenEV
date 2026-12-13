import fs from 'node:fs';
const p=fs.readFileSync('tmp/diagram-layout-20261118/main.txt','utf8').split('\f');
p.forEach((v,i)=>{const lines=v.split('\n').filter(l=>/技术路线图|方法谱系|研究实施流程图|总体架构|可追溯链路|原型设计|记录模板|证据链|预测融合框架/.test(l));if(lines.length)console.log(i+1,lines.join(' | '));});
