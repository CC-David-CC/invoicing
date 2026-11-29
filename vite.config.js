import {readFileSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import { defineConfig } from 'vite';

export default defineConfig({

  base: './',
  publicDir: false,
  plugins: [{
    name:'invoicing-hosted-assets',
    generateBundle() {
      const add = name => this.emitFile({type:'asset',fileName:name,source:readFileSync(join('public',name))});
      for (const name of ['manifest.json','favicon.ico','icon-192.png','icon-512.png','icon-512-maskable.png']) add(name);
      for (const folder of ['legal']) for (const name of readdirSync(join('public',folder))) add(folder+'/'+name);
    },
  }],

  build: { rollupOptions:{input:['index.html','native.html']},target: 'es2022', cssTarget: 'safari15' },
  test: {
    environment: 'node',
    include: ['tests/**/*.test.js'],
  },
});
