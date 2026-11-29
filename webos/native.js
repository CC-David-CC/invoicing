import '../src/styles/index.css';
import {store,ownsAttachmentPath} from '../src/lib/store.js';
import {validateBackup} from '../src/lib/backup.js';
import {validReceiptSnapshot} from '../src/lib/money.js';
import {initialize,projectFiles} from '../src/lib/workspace.js';
import {mountShell} from '../src/ui/shell.js';
import {applyTheme} from '../src/ui/theme.js';

function references(backup){
  const seen=new Set(),refs=[];
  for(const [year,list] of Object.entries(backup.docs)){
    if(!/^\d{4}$/.test(year)||!Array.isArray(list))throw Error('Invalid billing year.');
    for(const d of list){
      if(!d?.id||seen.has(d.id)||!['invoice','quote'].includes(d.kind)||!Array.isArray(d.items)||!Array.isArray(d.payments))throw Error('Invalid billing document.');
      if(d.trashedPayments!=null&&!Array.isArray(d.trashedPayments))throw Error('Invalid removed payment records.');
      for(const payment of [...d.payments,...(d.trashedPayments??[])]){
        if(payment?.receiptSnapshot!==undefined&&!validReceiptSnapshot(payment.receiptSnapshot))throw Error('Invalid issued receipt totals.');
      }
      seen.add(d.id);
      for(const a of d.attachments||[]){
        if(!ownsAttachmentPath(d.id,a.path))throw Error('Invalid invoice attachment.');
        refs.push(a);
      }
    }
  }
  return refs;
}
window.prepareWebOSProject=async(doc,identity,codec)=>{
  let backup,blobs=new Map();
  if(doc){
    const result=validateBackup(doc.backup);
    if(!result.ok||!doc.backup.docs||result.tokens.length)throw Error('Invalid local invoice backup.');
    const refs=references(doc.backup);
    blobs=codec.unpack(refs,doc.files);
    backup=result.data;
  }
  initialize(identity,backup,blobs);
  await store.init();
  return {activate(change){applyTheme(store.settings.theme);history.replaceState(null,'',location.pathname+'#/invoices');mountShell(document.querySelector('#app'));store.addEventListener('change',change);},
    async snapshot(){const backup=structuredClone(store.exportAll());return {backup,files:await codec.pack(references(backup),p=>projectFiles().read(p))};}};
};
