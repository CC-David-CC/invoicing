import {mountBinaryStudio} from './binary-studio.mjs';
import manifest from './app.json' with {type:'json'};

function element(tag,text) {
  const node=document.createElement(tag);
  if (text!==undefined) node.textContent=text;
  return node;
}

function button(text,action) {
  const control=element('button',text);
  control.type='button';
  control.onclick=action;
  return control;
}

function label(text,control) {
  const node=element('label',text+' ');
  node.append(control);
  return node;
}

function installBilling(view,host,context,signal) {
  const launch=button('Time billing',open);
  view.element.querySelector('.binary-studio-tools').append(launch);
  const request=(operation,fields={})=>context.files.request(operation,{resource:manifest.id,...fields});
  async function accepted(path) {
    const file=await context.files.read(path,{signal});
    const info=await context.files.version(path,{signal});
    if (info.sha256!==file.sha256 || !info.acceptedRevision) throw Error('Reopen the latest saved project.');
    return {path,revision:info.acceptedRevision,document:JSON.parse(new TextDecoder().decode(file.data))};
  }

  function open() {
    if (view.element.querySelector('.invoice-time-billing')) return;
    const dialog=element('dialog');
    dialog.className='invoice-time-billing';
    dialog.setAttribute('aria-label','Time billing');
    dialog.style.cssText='max-width:90vw;max-height:85dvh;overflow:auto';
    const business=element('select'),work=element('select'),customer=element('select'),currency=element('input');
    const summary=element('p'),sourceName=element('p'),receipts=element('ul');
    summary.setAttribute('role','status');
    currency.maxLength=3;
    currency.autocomplete='off';
    const choose=button('Choose timesheet',()=>run(async()=>{
      const picked=await host.storage.pickWorkspaceFile({extensions:['.timesheet'],signal});
      if (!picked) return;
      source=await accepted(String(picked).replace(/^\//,''));
      const backup=source.document.backup;
      work.replaceChildren(...backup.projects.filter(row=>!row.archived).map(row=>new Option(row.name,row.id)));
      currency.value=backup.settings.currency||'USD';
      sourceName.textContent=source.path;
    }));
    const connect=button('Connect billing',()=>run(async()=>{
      const binding=view.inspect();
      if (binding.dirty || binding.path!==destination.path || binding.acceptedRevision!==destination.revision) {
        throw Error('Save and reopen the current invoice book before connecting billing.');
      }
      const value=currency.value.trim().toUpperCase();
      if (!/^[A-Z]{3}$/.test(value)) throw Error('Enter a three-letter billing currency.');
      await request('route-time',{business:business.value,path:destination.path,revision:destination.revision,
        sourcePath:source.path,sourceRevision:source.revision,workProject:work.value,customer:customer.value,currency:value});
      await refreshStatus();
    }));
    const refresh=button('Refresh receipts',()=>run(refreshStatus));
    const close=button('Close',()=>dialog.close());
    dialog.append(element('h2','Time billing'),label('Business',business),sourceName,choose);
    const mapping=element('p');
    mapping.append(label('Work project',work),' ',label('Customer',customer),' ',label('Currency',currency));
    const actions=element('p');
    actions.append(connect,refresh,close);
    dialog.append(mapping,summary,receipts,actions);
    let source=null,destination=null,busy=false;

    function updateControls() {
      const blocked=busy || !business.value || !destination;
      for (const control of [choose,refresh,customer,currency]) control.disabled=blocked;
      work.disabled=blocked || !work.value;
      connect.disabled=blocked || !source || !work.value || !customer.value;
    }
    async function refreshStatus() {
      const result=await request('time-status',{business:business.value,path:destination.path});
      const routes=result.routes;
      receipts.replaceChildren();
      for (const route of routes) {
        const item=element('li',route.currency+' · '+route.posted+' delivered · '+route.pending+' pending');
        if (route.issue) item.append(element('p',route.issue));
        if (route.receipts.length) {
          const entries=element('ul');
          for (const receipt of route.receipts) entries.append(element('li','Accepted invoice book revision '+receipt.revision));
          item.append(entries);
        }
        receipts.append(item);
      }
      summary.textContent=routes.length?'Billing routes loaded. Reopen the book after delivery to see the new invoice.':'No route for this business and invoice book.';
    }
    async function run(action) {
      if (busy || !dialog.open) return;
      busy=true;
      updateControls();
      try { await action(); }
      catch (error) {
        if (dialog.open && !signal.aborted) summary.textContent=error.status===409
          ? 'A saved revision or billing route changed. Reopen the projects and review the route.' : error.message;
      } finally {
        busy=false;
        updateControls();
      }
    }
    business.onchange=()=>void run(refreshStatus);
    work.onchange=()=>{updateControls();};
    customer.onchange=updateControls;
    const end=()=>dialog.close();
    dialog.onclose=()=>{
      signal.removeEventListener('abort',end);
      dialog.remove();
      if (!signal.aborted) launch.focus();
    };
    signal.addEventListener('abort',end,{once:true});
    view.element.append(dialog);
    dialog.showModal();
    void run(async()=>{
      const binding=view.inspect();
      if (binding.dirty || !binding.path || !binding.acceptedRevision) throw Error('Save and reopen the accepted invoice book first.');
      const {businesses}=await request('team-list');
      business.append(...businesses.filter(row=>row.role==='manager').map(row=>new Option(row.name,row.id)));
      if (!business.value) throw Error('A business manager can configure time billing.');
      destination=await accepted(binding.path);
      if (destination.revision!==binding.acceptedRevision) {
        // Receipts remain visible for a route whose delivery advanced Files.
        await refreshStatus();
        return;
      }
      const clients=destination.document.backup.clients.filter(row=>!row.deletedAt);
      customer.append(...clients.map(row=>new Option(row.name,row.id)));
      await refreshStatus();
    });
  }
}

export function mount(host) {
  const view=mountBinaryStudio(host, {
    name:manifest.name,extension:manifest.extension,openExtensions:[manifest.extension],
    browserSession:true,scopedStorage:true,
  });
  if (host.session().public.kind!=='registered') return view;
  const controller=new AbortController();
  const dispose=view.dispose;
  view.dispose=()=>{controller.abort(); dispose();};
  view.ready.then(async()=>{
    const context=await host.storage.workspaceFileContext();
    if (!context.valid() || controller.signal.aborted) return;
    const {installTeamProjects}=await import('./team-projects.mjs');
    await installTeamProjects(view,context,controller.signal,manifest);
    if (!controller.signal.aborted) installBilling(view,host,context,controller.signal);
  }).catch(error=>{
    if (!controller.signal.aborted && ![403,404].includes(error.status)) console.warn('Invoicing team controls unavailable.',error.message);
  });
  return view;
}
