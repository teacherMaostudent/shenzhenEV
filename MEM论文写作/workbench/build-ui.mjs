import {cpSync, mkdirSync} from 'node:fs';
const out = new URL('./src/main/resources/static/', import.meta.url);
mkdirSync(out, {recursive: true});
cpSync(new URL('./ui/', import.meta.url), out, {recursive: true});
cpSync(new URL('./node_modules/vue/dist/vue.global.prod.js', import.meta.url), new URL('vue.js', out));
