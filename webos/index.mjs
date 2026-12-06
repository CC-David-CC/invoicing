import {createAppProjectStore,mountBinaryStudio} from './binary-studio.mjs';
import manifest from './app.json' with {type:'json'};

const maxBytes=32*1024*1024;
const projectStore=createAppProjectStore({resource:manifest.id,name:manifest.name,maxBytes});
const accountingStore=createAppProjectStore({resource:'accounting',name:'Accounting',maxBytes});
const timeStore=createAppProjectStore({resource:'time-tracking',name:'Time Tracking',maxBytes:128*1024*1024});
const bookSelector=({path,project})=>project ? {project} : {path};

async function readNamed(files,path,signal) {
  const file=await files.read(path,{signal});
  const info=await files.version(path,{signal});
  if (info.sha256!==file.sha256 || !info.acceptedRevision) throw Error('Reopen the latest saved project.');
  return {path,revision:info.acceptedRevision,document:JSON.parse(new TextDecoder().decode(file.data))};
}

async function readProject(store,files,project,revision=null) {
  const accepted=await store.open(files,project,revision);
  return {project,title:accepted.title,revision:accepted.acceptedRevision,
    document:JSON.parse(new TextDecoder().decode(accepted.data))};
}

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

  function open() {
    if (view.element.querySelector('.invoice-time-billing')) return;
    const dialog=element('dialog');
    dialog.className='invoice-time-billing';
    dialog.setAttribute('aria-label','Time billing');
    dialog.style.cssText='max-width:90vw;max-height:85dvh;overflow:auto';
    const business=element('select'),work=element('select'),customer=element('select'),currency=element('input');
    const timesheets=element('select'),catalogLabel=label('Saved timesheet',timesheets);
    const versions=new Map();
    let next=null;
    timesheets.append(new Option('Choose saved timesheet',''));
    catalogLabel.hidden=true;
    const summary=element('p'),sourceName=element('p'),receipts=element('ul');
    summary.setAttribute('role','status');
    currency.maxLength=3;
    currency.autocomplete='off';
    const choose=button('Choose timesheet',()=>run(async()=>{
      const picked=await host.storage.pickWorkspaceFile({extensions:['.timesheet'],signal});
      if (!picked) return;
      timesheets.value='';
      selectSource(null);
      selectSource(await readNamed(context.files,String(picked).replace(/^\//,''),signal));
    }));
    const moreTimesheets=button('More timesheets',()=>run(loadTimesheets));
    moreTimesheets.hidden=true;
    const connect=button('Connect billing',()=>run(async()=>{
      const binding=view.inspect();
      if (binding.dirty || (binding.project??null)!==(destination.project??null) ||
          (binding.path??null)!==(destination.path??null) || binding.acceptedRevision!==destination.revision) {
        throw Error('Save and reopen the current invoice book before connecting billing.');
      }
      const value=currency.value.trim().toUpperCase();
      if (!/^[A-Z]{3}$/.test(value)) throw Error('Enter a three-letter billing currency.');
      const sourceSelector=source.project ? {sourceProject:source.project} : {sourcePath:source.path};
      await request('route-time',{business:business.value,...bookSelector(destination),revision:destination.revision,
        ...sourceSelector,sourceRevision:source.revision,workProject:work.value,customer:customer.value,currency:value});
      await refreshStatus();
    }));
    const refresh=button('Refresh receipts',()=>run(refreshStatus));
    const close=button('Close',()=>dialog.close());
    dialog.append(element('h2','Time billing'),label('Business',business),catalogLabel,moreTimesheets,sourceName,choose);
    const mapping=element('p');
    mapping.append(label('Work project',work),' ',label('Customer',customer),' ',label('Currency',currency));
    const actions=element('p');
    actions.append(connect,refresh,close);
    dialog.append(mapping,summary,receipts,actions);
    let source=null,destination=null,busy=false;

    function selectSource(value) {
      source=value;
      const backup=value?.document.backup;
      work.replaceChildren(...(backup?.projects ?? []).filter(row=>!row.archived).map(row=>new Option(row.name,row.id)));
      currency.value=backup?.settings.currency||'USD';
      sourceName.textContent=value?.title ?? value?.path ?? '';
    }
    async function loadTimesheets() {
      const page=await timeStore.list(context.files,next);
      for (const row of page.projects) {
        versions.set(row.id,row.acceptedRevision);
        timesheets.append(new Option(row.title,row.id));
      }
      catalogLabel.hidden=!versions.size;
      next=page.next;
      moreTimesheets.hidden=!next;
    }
    function updateControls() {
      const blocked=busy || !business.value || !destination;
      for (const control of [choose,refresh,customer,currency,timesheets,moreTimesheets]) control.disabled=blocked;
      work.disabled=blocked || !work.value;
      connect.disabled=blocked || !source || !work.value || !customer.value;
    }
    async function refreshStatus() {
      const result=await request('time-status',{business:business.value,...bookSelector(destination)});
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
    timesheets.onchange=()=>void run(async()=>{
      const id=timesheets.value;
      selectSource(null);
      if (id) selectSource(await readProject(timeStore,context.files,id,versions.get(id)));
    });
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
      if (binding.dirty || !(binding.path||binding.project) || !binding.acceptedRevision) throw Error('Save and reopen the accepted invoice book first.');
      const {businesses}=await request('team-list');
      business.append(...businesses.filter(row=>row.role==='manager').map(row=>new Option(row.name,row.id)));
      if (!business.value) throw Error('A business manager can configure time billing.');
      destination=binding.project
        ? await readProject(projectStore,context.files,binding.project)
        : await readNamed(context.files,binding.path,signal);
      if (destination.revision!==binding.acceptedRevision) {
        // A delivery may have advanced the book after this editor opened.
        await refreshStatus();
        return;
      }
      const clients=destination.document.backup.clients.filter(row=>!row.deletedAt);
      customer.append(...clients.map(row=>new Option(row.name,row.id)));
      await refreshStatus();
      try { await loadTimesheets(); }
      catch(error) { if (![403,404].includes(error.status)) throw error; }
    });
  }
}

function installLedger(view,host,context,signal) {
  const launch=button('Accounting posting',open);
  view.element.querySelector('.binary-studio-tools').append(launch);
  const request=(operation,fields)=>context.files.request(operation,{resource:manifest.id,...fields});
  const kinds=[
    ['receivable','Accounts receivable',['ar']],
    ['revenue','Revenue',['income','otherIncome']],
    ['tax','Tax payable',['otherCurrentLiability']],
    ['bank','Settlement account',['bank','otherCurrentAsset']],
    ['bad-debt','Bad-debt expense',['expense','otherExpense']],
  ];

  function open() {
    if (view.element.querySelector('.invoice-accounting-posting')) return;
    const dialog=element('dialog');
    dialog.className='invoice-accounting-posting';
    dialog.setAttribute('aria-label','Accounting posting');
    dialog.style.cssText='max-width:90vw;max-height:85dvh;overflow:auto';
    const business=element('select'),books=element('select'),domain=element('input'),confirmed=element('input');
    const projects=element('select');
    const projectRevisions=new Map();
    projects.add(new Option('Choose project',''));
    let nextProject=null;
    const status=element('p'),fileName=element('p'),receipts=element('ul');
    domain.maxLength=120;
    confirmed.type='checkbox';
    status.setAttribute('role','status');
    const fields=new Map(kinds.map(([key])=>[key,element('select')]));
    let binding=null,target=null,ledgers=[],busy=false;

    const choose=button('Choose Accounting file',()=>run(async()=>{
      const selected=await host.storage.pickWorkspaceFile({extensions:['.accountingbook'],signal});
      if (!selected) return;
      projects.value='';
      setTarget(null);
      setTarget(await readNamed(context.files,String(selected).replace(/^\//,''),signal));
    }));
    const more=button('More Accounting projects',()=>run(()=>loadProjects(nextProject)));
    const connect=button('Connect Accounting',()=>run(async()=>{
      const current=view.inspect();
      if (!binding || current.dirty || current.path!==binding.path || current.project!==binding.project ||
          current.acceptedRevision!==binding.acceptedRevision)
        throw Error('Save and reopen the current invoice book before connecting Accounting.');
      const selected=ledgers.find(b=>b.id===books.value);
      const accounts=Object.fromEntries([...fields].map(([key,select])=>[key,select.value]));
      const destination=target.project ? {destinationProject:target.project} : {destination:target.path};
      await request('ledger-route',{business:business.value,...bookSelector(binding),revision:binding.acceptedRevision,
        ...destination,destinationRevision:target.revision,destinationBook:selected.id,
        currency:selected.doc.backup.settings.currency||'USD',accounts,referenceDomain:domain.value.trim()||null});
      await refresh();
    }));
    const refreshButton=button('Refresh journal receipts',()=>run(refresh));
    const close=button('Close',()=>dialog.close());
    const controls=element('p');
    controls.append(connect,' ',refreshButton,' ',close);
    dialog.append(element('h2','Accounting posting'),label('Business',business),label('Saved Accounting project',projects),more,choose,fileName,
      label('Destination book',books));
    for (const [key,text] of kinds) {
      const row=element('p');
      row.append(label(text,fields.get(key)));
      dialog.append(row);
    }
    const confirm=element('p');
    confirm.append(label('Opening invoice balances are recorded in the selected book',confirmed));
    dialog.append(label('Bank reference domain',domain),confirm,
      element('p','New invoice issues and receipts post automatically. Use the same bank reference domain across apps that share the settlement account.'),
      status,receipts,controls);

    async function loadProjects(after) {
      const page=await accountingStore.list(context.files,after);
      for (const project of page.projects) {
        projectRevisions.set(project.id,project.acceptedRevision);
        projects.add(new Option(project.title,project.id));
      }
      nextProject=page.next;
    }

    function setTarget(saved) {
      target=saved;
      const doc=saved?.document;
      ledgers=doc ? [{id:doc.location?.id??'@primary',name:doc.location?.name??'Primary book',doc},
        ...(doc.books??[]).map(b=>({id:b.profile.id,name:b.profile.name,doc:b.document}))] : [];
      books.replaceChildren(...ledgers.map(book=>new Option(
        book.name+' · '+(book.doc.backup.settings.currency||'USD'),book.id)));
      fileName.textContent=saved?.title??saved?.path??'';
      fillAccounts();
    }

    function fillAccounts() {
      const rows=ledgers.find(b=>b.id===books.value)?.doc.backup.collections.accounts??[];
      for (const [key,,types] of kinds) fields.get(key).replaceChildren(new Option('Choose account',''),
        ...rows.filter(row=>row.active!==false&&types.includes(row.type)).map(row=>new Option(row.name,row.id)));
      confirmed.checked=false;
      update();
    }
    function update() {
      const unavailable=busy||!binding||!business.value;
      choose.disabled=unavailable;
      projects.disabled=unavailable||!projectRevisions.size;
      more.hidden=!nextProject;
      more.disabled=unavailable;
      refreshButton.disabled=unavailable;
      books.disabled=unavailable||!target;
      connect.disabled=books.disabled||!confirmed.checked||[...fields.values()].some(select=>!select.value);
      for (const select of fields.values()) select.disabled=books.disabled;
    }
    async function refresh() {
      const {routes}=await request('ledger-status',{business:business.value,...bookSelector(binding)});
      const rows=routes.flatMap(route=>route.receipts);
      const delivered=rows.filter(row=>row.revision).length;
      status.textContent=routes.length
        ? delivered+' posted · '+(rows.length-delivered)+' pending'
        : 'No Accounting route for this business and invoice book.';
      receipts.replaceChildren(...rows.map(row=>element('li',
        [row.date,row.kind.replace('invoice-',''),row.revision??row.issue??'Pending'].join(' · '))));
    }
    async function run(action) {
      if (busy || !dialog.open) return;
      busy=true;
      update();
      try { await action(); }
      catch (error) {
        if (dialog.open&&!signal.aborted) status.textContent=error.status===409
          ? 'Reopen the current projects and check any existing route.' : error.message;
      } finally { busy=false;update(); }
    }
    business.onchange=()=>{if (binding) void run(refresh);};
    projects.onchange=()=>void run(async()=>{
      const id=projects.value;
      setTarget(null);
      if (id) setTarget(await readProject(accountingStore,context.files,id,projectRevisions.get(id)));
    });
    books.onchange=fillAccounts;
    confirmed.onchange=update;
    for (const field of fields.values()) field.onchange=update;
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
      const current=view.inspect();
      if (current.dirty || !(current.path||current.project) || !current.acceptedRevision) throw Error('Save and reopen the invoice book first.');
      const {businesses}=await request('team-list',{});
      business.append(...businesses.filter(row=>row.role==='manager').map(row=>new Option(row.name,row.id)));
      if (!business.value) throw Error('A business manager can configure Accounting posting.');
      binding=current;
      await refresh();
      try { await loadProjects(null); }
      catch (error) { if (![403,404].includes(error.status)) throw error; }
    });
  }
}

async function applyCcSettlement({files, path, project, acceptedRevision, dirty}, {invoice, reference, principal, value, terms, refundCase}) {
  if (dirty) throw Error('Save the invoice book before applying the settlement.');
  if (refundCase) {
    const result=await files.request('refund-apply',{resource:manifest.id,id:refundCase,revision:acceptedRevision,reference});
    return result.refund.revision;
  }
  const result=await files.request('cc-apply',{resource:manifest.id,...bookSelector({path,project}),
    revision:acceptedRevision,invoice,reference,principal,value,terms});
  return result.acceptedRevision;
}

function installCcSettlement(view,context,signal) {
  const launch=button('CodiCoin settlements',open);
  view.element.querySelector('.binary-studio-tools').append(launch);

  async function open() {
    if (view.element.querySelector('.invoice-cc-settlement')) return;
    const dialog=element('dialog');
    dialog.className='invoice-cc-settlement';
    dialog.setAttribute('aria-label','CodiCoin settlements');
    dialog.style.cssText='max-width:90vw;max-height:85dvh;overflow:auto;overflow-wrap:anywhere';
    const form=element('form'), invoice=element('select'), transfer=element('input');
    const principal=element('input'), value=element('input'), terms=element('textarea');
    const details=element('p'), status=element('p');
    status.setAttribute('role','status');
    transfer.required=true;
    transfer.maxLength=73;
    transfer.autocomplete='off';
    principal.inputMode='numeric';
    principal.maxLength=19;
    principal.required=true;
    value.inputMode='decimal';
    value.maxLength=17;
    value.required=true;
    terms.required=true;
    terms.maxLength=600;
    terms.rows=3;
    let reviewed=null, book=null;
    const coins=value=>BigInt(value).toLocaleString()+' CC';
    const review=button('Review Ledger receipt',()=>void run(async()=>{
      const reference=transfer.value.trim();
      if (!/^transfer:[a-f0-9]{64}$/.test(reference)) throw Error('Paste the transfer reference from Ledger.');
      reviewed=null;
      details.textContent='';
      const receipt=await context.files.request('cc-status',{resource:manifest.id,reference});
      reviewed=receipt;
      principal.value=receipt.availablePrincipal==='0' ? '' : receipt.availablePrincipal;
      details.textContent='Received '+coins(receipt.amount)+' on '+new Date(receipt.finishedAt*1000).toISOString().slice(0,10)
        +'. Payer’s fee '+coins(receipt.fee)+'. Available to apply '+coins(receipt.availablePrincipal)+'.'
        +' Payer '+(receipt.payerName??receipt.sender)+'.'
        +(receipt.purpose?' '+receipt.purpose:'');
    }));
    const apply=element('button','Apply settlement');
    apply.type='submit';
    const close=button('Close',end);
    const chosen=label('Amount applied in invoice currency',value);
    const updateCurrency=()=>{
      const denom=invoice.selectedOptions[0]?.dataset.currency;
      chosen.firstChild.textContent='Amount applied in '+(denom||'invoice currency')+' ';
    };
    invoice.onchange=()=>{updateCurrency();enabled();};
    form.style.cssText='display:grid;gap:.55rem';
    form.append(label('Issued invoice',invoice),label('Ledger transfer reference',transfer),review,details,
      label('CC principal applied',principal),chosen,label('Agreed settlement terms',terms),apply);
    dialog.append(element('h2','CodiCoin settlements'),form,status,close);
    view.element.append(dialog);
    dialog.showModal();
    signal.addEventListener('abort',end,{once:true});
    dialog.addEventListener('close',end,{once:true});
    function end() {
      signal.removeEventListener('abort',end);
      dialog.remove();
      if (!signal.aborted) launch.focus();
    }
    const enabled=()=>{
      review.disabled=form.inert||!book;
      apply.disabled=form.inert||!book||!invoice.value||reviewed?.reference!==transfer.value.trim();
    };
    transfer.oninput=()=>{
      reviewed=null;
      details.textContent='';
      status.textContent='';
      enabled();
    };
    async function run(task) {
      if (form.inert||!dialog.open||signal.aborted||!context.valid()) return;
      form.inert=true;
      enabled();
      status.textContent='';
      try {await task();}
      catch (error) {if (dialog.isConnected&&!signal.aborted) status.textContent=error.message;}
      finally {form.inert=false;enabled();}
    }
    form.onsubmit=event=>{
      event.preventDefault();
      void run(async()=>{
        if (reviewed?.reference!==transfer.value.trim()) throw Error('Review the confirmed Ledger receipt first.');
        const current=view.inspect();
        if (current.dirty||current.project!==book.project||current.path!==book.path||current.acceptedRevision!==book.acceptedRevision) {
          throw Error('Save the invoice book and reopen CodiCoin settlements.');
        }
        const input={invoice:invoice.value,reference:reviewed.reference,principal:principal.value.trim(),
          value:value.value.trim(),terms:terms.value.trim()};
        const applied=await view.element.querySelector('iframe').runSavedProjectCommand(input);
        if (!applied) throw Error('Save the invoice book before applying the settlement.');
        book=view.inspect();
        status.textContent='CodiCoin settlement saved. Open the invoice to view its balance and receipt.';
      });
    };
    enabled();
    await run(async()=>{
      book=view.inspect();
      if (book.dirty||!(book.path||book.project)||!book.acceptedRevision) {
        book=null;
        throw Error('Open a saved invoice book first.');
      }
      const saved=book.project
        ? await readProject(projectStore,context.files,book.project,book.acceptedRevision)
        : await readNamed(context.files,book.path,signal);
      if (saved.revision!==book.acceptedRevision) {
        book=null;
        throw Error('Reopen the latest invoice book.');
      }
      const docs=Object.values(saved.document.backup.docs).flat()
        .filter(doc=>doc.kind==='invoice'&&doc.status==='sent'&&!doc.deletedAt);
      for (const doc of docs) {
        const currency=doc.currency||'USD';
        const option=new Option(doc.number+' · '+currency,doc.id);
        option.dataset.currency=currency;
        invoice.append(option);
      }
      if (!invoice.options.length) throw Error('This book has no issued invoices.');
      updateCurrency();
    });
  }
}

export function mount(host) {
  const view=mountBinaryStudio(host, {
    name:manifest.name,extension:manifest.extension,openExtensions:[manifest.extension],
    browserSession:true,scopedStorage:true,projectStore,savedProjectCommand:applyCcSettlement,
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
    if (controller.signal.aborted) return;
    installBilling(view,host,context,controller.signal);
    installLedger(view,host,context,controller.signal);
    installCcSettlement(view,context,controller.signal);
    const {installRefundCases}=await import('./refund-cases.mjs');
    installRefundCases(view,context,controller.signal,'invoicing');
    const {installMarketTrades}=await import('./market-trades.mjs');
    installMarketTrades(view,context,controller.signal,manifest.id);
    const {installVendorBillReview} = await import('./vendor-bill-review.mjs');
    installVendorBillReview(view,context,controller.signal,manifest.id);
    const {installConcessionRoyalties}=await import('./concession-royalties.mjs');
    installConcessionRoyalties(view,context,controller.signal,manifest.id);
    const {installCommercialLoans}=await import('./commercial-loans.mjs');
    installCommercialLoans(view,context,controller.signal,manifest.id);
    const {installWarrantyCallbacks}=await import('./warranty-callbacks.mjs');
    installWarrantyCallbacks(view,context,controller.signal,'billing');
  }).catch(error=>{
    if (!controller.signal.aborted && ![403,404].includes(error.status)) console.warn('Invoicing team controls unavailable.',error.message);
  });
  return view;
}
