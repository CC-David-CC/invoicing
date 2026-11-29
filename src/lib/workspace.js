const values=new Map(), files=new Map();
let actor;
const settings={async get(key){return values.get(key);},async set(key,value){values.set(key,structuredClone(value));}};
const documents={
  async read(path){if(!files.has(path))throw Error('File not found');return files.get(path);},
  async write(path,value){files.set(path,value instanceof Blob?value:new Blob([value]));},
  async delete(path,options){files.delete(path);if(options?.recursive)for(const key of files.keys())if(key.startsWith(path+'/'))files.delete(key);}
};
export const projectFiles=()=>import.meta.env?.PROD?documents:globalThis.puter.fs;
export const projectSettings=()=>import.meta.env?.PROD?settings:globalThis.puter.kv;
export const projectUser=()=>import.meta.env?.PROD?Promise.resolve(actor):globalThis.puter.auth.getUser();
export function initialize(identity,backup,blobs){
  actor={username:identity.displayName,uuid:identity.owner};
  for(const key of ['clients','items','recurring']) values.set('invc:'+key+':v1',JSON.stringify(backup?.[key]||[]));
  values.set('invc:settings:v1',JSON.stringify({...backup?.settings,onboarded:true,sampleData:false,share:null,paymentLink:{kind:'none',value:''}}));
  values.set('invc:years:v1',JSON.stringify(Object.keys(backup?.docs||{})));
  for(const [year,docs] of Object.entries(backup?.docs||{}))files.set('invoicing-data/docs-'+year+'.json',new Blob([JSON.stringify(docs)]));
  for(const [path,blob] of blobs)files.set(path,blob);
}
