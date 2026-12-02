"""Verify Invoicing to Accounting from signed Files writes in isolation."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import base64
import json
import secrets
import time
from uuid import uuid4

import psycopg


def replay(database, grocery, accounting, *, catalog=False, retirement=False, migration=None, timesheet=None):
    if retirement:
        expected,count = ('webos_qa_retired_time_package01',234) if migration else ('webos_qa_retired_invoicing_package01',235)
        if database!=expected or timesheet is None:
            raise ValueError('Use the isolated Invoicing retirement restore and timesheet fixture')
    elif not database.startswith('webos_qa_invoice_ledger'):
        raise ValueError('The rehearsal needs an isolated invoice database')
    checks=[]
    with psycopg.connect(dbname=database) as db:
        sql=db.execute
        sql("SET LOCAL statement_timeout='70s'")
        if retirement:
            assert sql('SELECT count(*) FROM webos_release.migration').fetchone()==(count,)
            if migration:
                sql('SET LOCAL ROLE webos_live_migrator')
                sql(migration)
                sql('RESET ROLE')
        epochs=sql('SELECT t.epoch::text,a.epoch::text FROM webos_files.tree_authority t '
                   'CROSS JOIN webos_files.admission_authority a').fetchone()

        def check(label, result):
            assert result,label
            checks.append(label)

        def account(previews):
            subject,sid='user:'+str(uuid4()),str(uuid4())
            x,y=(secrets.token_urlsafe(32) for _ in range(2))
            sql('INSERT INTO webos_identity.account(subject,username,password_hash,created) VALUES(%s,%s,%s,1)',
                (subject,'qaledger'+uuid4().hex[:12],'unusable'))
            sql('INSERT INTO webos_identity.registered_session VALUES(%s,%s,%s,0,%s,%s,%s)',
                (secrets.token_urlsafe(32),sid,subject,int(time.time())+1800,x,y))
            sql('INSERT INTO webos_teams.enrolled VALUES(%s)',(subject,))
            for app in previews:
                sql('INSERT INTO webos_files.app_preview VALUES(%s,%s)',(app,subject))
            return subject,sid,x,y,*epochs

        @contextmanager
        def session(subject, ready=True):
            with db.transaction():
                sql('SET LOCAL ROLE webos_live_files')
                assert sql('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()==(False,False)
                for key,value in zip(('subject','session','key_x','key_y','tree_epoch','admission_epoch'),subject,strict=True):
                    sql('SELECT set_config(%s,%s,true)',('webos_files.'+key,value))
                if ready and sql('SELECT webos_files.open_home()').fetchone()==('pending',):
                    sql("SELECT webos_files.finish_tree_home(ARRAY['Documents'])")
                yield
                sql('RESET ROLE')

        def ref(info):
            return f'{info[0]}.{info[1]}'

        ids = {}
        accounting = deepcopy(accounting)

        def project(name):
            return ids.setdefault(name, uuid4())

        def schema(name):
            return {'.accountingbook':'webos_accounting','.timesheet':'webos_time',
                    '.invoicebook':'webos_invoice'}['.'+name.rsplit('.',1)[1]]

        def fields(row):
            item, title, revision, digest, size = row[:5]
            return item, int(revision.rsplit('.', 1)[1]), digest, size, True

        def latest(name):
            if catalog:
                return fields(sql(f'SELECT * FROM {schema(name)}.open_project(%s,NULL)', (project(name),)).fetchone())
            return sql('SELECT * FROM webos_files.file_info(%s)',([name],)).fetchone()

        def save(name, doc, prior=None):
            data=json.dumps(doc,ensure_ascii=False).encode()
            if catalog:
                return fields(sql(f'SELECT * FROM {schema(name)}.save_project(%s,%s,%s,%s)',
                                  (project(name),name,ref(prior) if prior else None,data)).fetchone())
            return sql('SELECT * FROM webos_files.accept_transfer(%s,%s,%s,%s,%s)',
                       ([name],prior[2] if prior else None,data,sha256(data).hexdigest(),ref(prior) if prior else None)).fetchone()

        def reject(label,state,action):
            try:
                with db.transaction():
                    action()
            except psycopg.Error as error:
                assert error.sqlstate==state,(label,error.sqlstate,str(error))
            else:
                raise AssertionError(label)
            checks.append(label)

        manager=account(('invoicing','accounting'))
        worker=account(('invoicing',))
        outside=account(('invoicing','accounting'))
        team=uuid4()
        inv='Hedgerow invoices.invoicebook'
        dest='Hedgerow books.accountingbook'
        mapping={part:next(a['id'] for a in accounting['backup']['collections']['accounts'] if a['name']==name)
            for part,name in [('bank','Checking'),('receivable','Accounts Receivable'),('revenue','Sales'),
                              ('tax','Sales Tax Payable'),('bad-debt','Advertising and Marketing')]}
        accounting['backup']['collections']['txns']=[]
        accounting['backup']['settings']['closeDate']='2026-11-30'
        accounting['projectId']=str(uuid4())
        destination_book=(accounting.get('location') or {}).get('id','@primary')
        simulated=deepcopy(grocery)
        simulated['projectId']=str(uuid4())
        simulated['backup']['docs'].clear()
        issued=deepcopy(grocery['backup']['docs']['2026'][0])
        issued.update(issueDate='2026-11-01',dueDate='2026-11-30')
        start=deepcopy(simulated)
        historical=dict(issued,id='already-issued',number='INV-OPENING')
        start['backup']['docs']['2026']=[historical,dict(issued,status='draft')]

        def commands():
            if catalog:
                return sql('SELECT webos_invoice.catalog_ledger_status(%s,%s)',(team,project(inv))).fetchone()[0][0]['receipts']
            return sql('SELECT webos_invoice.ledger_status(%s,%s)',(team,[inv])).fetchone()[0][0]['receipts']

        def config(source, ledger, name=inv, currency='USD'):
            if catalog:
                return sql('SELECT webos_invoice.route_catalog_ledger(%s,NULL,%s,%s,NULL,%s,%s,%s,%s,%s,%s)',
                    (team,project(name),ref(source),project(dest),ref(ledger),destination_book,currency,
                     json.dumps(mapping),'Hedgerow Checking')).fetchone()[0]
            return sql('SELECT webos_invoice.route_ledger(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                (team,[name],ref(source),[dest],ref(ledger),destination_book,currency,json.dumps(mapping),'Hedgerow Checking')).fetchone()[0]

        def share(row):
            if catalog:
                return sql("SELECT webos_teams.share_app_document('invoicing',%s,%s,%s,%s,'edit')",
                           (team,project(inv),ref(row),worker[0])).fetchone()[0]
            return sql("SELECT webos_teams.share_document('invoicing',%s,%s,%s,%s,'edit')",
                       (team,[inv],ref(row),worker[0])).fetchone()[0]

        def take(shared,name):
            if catalog:
                ids[name]=sql("SELECT webos_teams.take_app_document('invoicing',%s,%s,%s,%s)",
                              (team,shared,name,uuid4())).fetchone()[0]
            else:
                sql("SELECT webos_teams.take_document('invoicing',%s,%s,%s,%s)",(team,shared,name,uuid4()))

        def submit(shared,name,row,expected):
            if catalog:
                return sql("SELECT webos_teams.submit_app_document('invoicing',%s,%s,%s,%s,%s)",
                           (team,shared,project(name),ref(row),expected)).fetchone()[0]
            return sql("SELECT webos_teams.submit_document('invoicing',%s,%s,%s,%s,%s)",
                       (team,shared,[name],ref(row),expected)).fetchone()[0]

        def advance():
            return sql('SELECT webos_accounting.advance()').fetchone()[0]

        def clear_delay(route):
            sql("UPDATE webos_accounting.retry SET retry_after=clock_timestamp()-interval '1 second' WHERE event IN "
                "(SELECT event FROM webos_accounting.event WHERE route=%s)",(route,))

        def receipt(number, payment, paid, day, note):
            return dict(id='payment-'+str(number),number='RCT-'+str(number),amount=payment,date=day,
                        note=note,method='Bank transfer',receiptSnapshot=dict(invoiceNumber='INV-0001',currency='USD',
                            total=96,paid=paid,balance=96-paid))

        with session(manager):
            sql('SELECT webos_teams.create_business(%s,%s)',(team,'Hedgerow rehearsal'))
            sql('SELECT webos_teams.set_worker(%s,%s,true)',(team,worker[0]))
            base=save(inv,start)
            target=save(dest,accounting)
            check('Accounting accepts normalized project bytes through Files',target[4] is True)
            reject('Currency mismatch does not attach Accounting','22023',lambda:config(base,target,currency='GBP'))
            if catalog:
                reject('Accounting cannot open a known invoice book project ID','WF404',lambda:sql(
                       'SELECT * FROM webos_accounting.open_project(%s,NULL)',(project(inv),)))
                edited=deepcopy(start)
                edited['backup']['docs']['2026'][1]['notes']='Reviewed the catalog draft.'
                newer=save(inv,edited,base)
                check('Catalog edits have their own accepted revision',ref(newer)!=ref(base))
                reject('An older catalog invoice cannot establish a route','WF409',lambda:config(base,target))
                base=newer
            route=config(base,target)
            check('Route setup retries to the same identity',config(base,target)==route)
            check('The old issued invoice and the draft post nothing on connection',commands()==[] and advance() is None)
            copy=save('Copy.invoicebook',start)
            reject('A portable copy cannot acquire a second route in this business','WF409',lambda:config(copy,target,'Copy.invoicebook'))
            billed=deepcopy(start)
            billed['backup']['docs']['2026'][1]=issued
            accepted=save(inv,billed,base)
            paid_once=deepcopy(billed)
            paid_once['backup']['docs']['2026'][1]['payments']=[receipt(1,40,40,'2026-11-05','HH-TRANSFER-1')]
            received=save(inv,paid_once,accepted)
            paid_twice=deepcopy(paid_once)
            paid_twice['backup']['docs']['2026'][1]['payments'].append(receipt(2,56,96,'2026-11-09','HH-TRANSFER-2'))
            paid=save(inv,paid_twice,received)
            result=commands()
            check('Issue and two receipts have three distinct durable pending events',
                  [r['kind'] for r in result]==['invoice-issue','invoice-collection','invoice-collection']
                  and len({r['event'] for r in result})==3 and all(r['revision'] is None for r in result))
            reject('Stale receipts preserve both accepted editions','WF409',lambda:save(inv,paid_once,received))
            duplicate=deepcopy(paid_twice)
            duplicate['backup']['docs']['2026'][1]['payments'].append(receipt(3,56,152,'2026-11-09','HH-TRANSFER-2'))
            reject('Two invoice receipts cannot share one bank reference','WF409',lambda:save(inv,duplicate,paid))
            changed=deepcopy(paid_twice)
            changed['backup']['docs']['2026'][1]['items'][0]['rate']=9
            reject('Issued invoice value cannot change behind the journals','WF409',lambda:save(inv,changed,paid))
            reject('Restoring the old draft cannot hide issued postings','WF409',lambda:save(inv,start,paid))
            checking=deepcopy(start)
            checking['backup']['settings']['locations']=[{'id':'invalid','name':'Office','address':'Fixture','taxId':'',
                                                             'currency':'GBP','timeZone':'Europe/Typo'}]
            reject('Server refuses an invalid location even without a route','22023',lambda:save('Bad issuer.invoicebook',checking))
            share(paid)
            check('Closed period prevents all three journals without losing their source',advance()==0
                  and latest(dest)[:3]==target[:3] and commands()[0]['issue']=='Destination period is closed')
        with session(worker):
            reject('Worker cannot inspect manager delivery receipts','42501',commands)
            query = ('SELECT project,catalog FROM webos_teams.document_sources(%s) WHERE business=%s')
            shared, is_catalog = sql(query,('invoicing',team)).fetchone()
            assert is_catalog == catalog
            take(shared,'Worker.invoicebook')
            own=latest('Worker.invoicebook')
            allowed=deepcopy(paid_twice)
            allowed['backup']['docs']['2026'][1]['notes']='Receiving clerk checked the paperwork.'
            newcopy=save('Worker.invoicebook',allowed,own)
            worker_edition=submit(shared,'Worker.invoicebook',newcopy,ref(paid))
            check('Granted worker can submit a note without creating a financial event',worker_edition!=ref(paid))
            attempted=deepcopy(allowed)
            attempted['backup']['docs']['2026'][1]['payments'].append(receipt(3,10,106,'2026-11-12','WORKER-RECEIPT'))
            altered=save('Worker.invoicebook',attempted,newcopy)
            reject('Granted worker cannot create a financial posting for the manager','42501',
                   lambda:submit(shared,'Worker.invoicebook',altered,worker_edition))
        with session(outside):
            if catalog:
                reject('Another signed-in account cannot open a known invoice book ID','WF404',lambda:latest(inv))
            reject('Another signed-in manager cannot see the business ledger status','42501',commands)
        with session(manager):
            check('Granted note left exactly the same three pending events',len(commands())==3)
            paid=latest(inv)
            reopened=deepcopy(accounting)
            reopened['backup']['settings'].pop('closeDate')
            target=save(dest,reopened,target)
        clear_delay(route)
        with session(manager):
            class Interrupted(Exception):
                pass
            try:
                with db.transaction():
                    assert advance()==0
                    raise Interrupted
            except Interrupted:
                pass
            check('An uncommitted delivery leaves zero journal receipts',latest(dest)[:3]==target[:3]
                  and all(r['revision'] is None for r in commands()))
            revisions=[]
            for _ in range(3):
                assert advance()==0
                revisions.append(ref(latest(dest)))
            check('The issued invoice and two receipts post in order to unique revisions',
                  [r['revision'] for r in commands()]==revisions and advance() is None)
            check('Retried delivery returns the original accepted revision',
                  sql('SELECT webos_accounting.deliver(%s,%s)',(team,commands()[0]['event'])).fetchone()[0]==revisions[0]
                  and ref(latest(dest))==revisions[-1])

            corrected=deepcopy(allowed)
            row=corrected['backup']['docs']['2026'][1]
            row['trashedPayments']=[dict(row['payments'].pop(),deletedAt='2026-11-12T00:00:00Z')]
            updated=save(inv,corrected,paid)
            check('Retiring the recorded receipt queues one linked correction',commands()[-1]['kind']=='invoice-correction'
                  and commands()[-1]['revision'] is None)
            check('The linked correction posts exactly once',advance()==0 and advance() is None)
            reject('A stale gadget cannot restore the corrected receipt','WF409',lambda:save(inv,allowed,updated))

            writeoff=deepcopy(corrected)
            writeoff['backup']['docs']['2026'][1]['writeOff']={'date':'2026-11-14','reason':'Synthetic bad debt','at':1794657600000}
            written=save(inv,writeoff,updated)
            check('A write-off posts the remaining USD 56 to the configured bad-debt account',advance()==0 and advance() is None)
            cleared=deepcopy(corrected)
            cleared['backup']['docs']['2026'][1]['writeOffReversedOn']='2026-11-15'
            undo_edition=save(inv,cleared,written)
            if retirement:
                check('Undo write-off creates a pending linked reversal',len(commands())==6 and commands()[-1]['revision'] is None)
            else:
                check('Undo write-off creates one more linked reversal',advance()==0 and advance() is None and len(commands())==6)

        rows=sql('SELECT e.kind,e.reverses IS NOT NULL,array_agg(l.amount ORDER BY l.position) '
            'FROM webos_accounting.event e JOIN webos_accounting.event_line l USING(event) '
            'WHERE e.route=%s GROUP BY e.event ORDER BY e.ordinal,e.day,e.source_key',(route,)).fetchall()
        check('Independent signed integer lines match issue, two receipts and corrections',rows==[
            ('invoice-issue',False,[9600,-9600]),('invoice-collection',False,[4000,-4000]),
            ('invoice-collection',False,[5600,-5600]),('invoice-correction',True,[-5600,5600]),
            ('invoice-writeoff',False,[5600,-5600]),('invoice-correction',True,[-5600,5600])])
        generated=sql("SELECT count(*),bool_and(r.codec='accounting/1-json-1' AND c.digest IS NULL AND "
            "r.digest=encode(sha256(webos_files.revision_bytes(r.subject,r.id,r.ordinal)),'hex')) "
            "FROM webos_files.revision r LEFT JOIN webos_files.content c USING(digest) "
            "WHERE (r.subject,r.id)=(%s,%s)",(manager[0],target[0])).fetchone()
        check('Every destination edition regenerates with no serialized project content',generated==(7 if retirement else 8,True))
        for inclusive,expected in ((False,(9000,1800,10800)),(True,(7500,1500,9000))):
            sample=dict(items=[dict(qty=2,rate=50)],taxes=[dict(rate=20,label='VAT')],taxInclusive=inclusive,
                        discountType='percent',discountValue=10)
            check('Decimal VAT with discount '+('including tax' if inclusive else 'plus tax'),
                sql('SELECT * FROM webos_invoice.amounts(%s::jsonb)',(json.dumps(sample),)).fetchone()==expected)
        if catalog:
            check('No managed book has a named Files location',sql(
                'SELECT count(*) FROM webos_files.location WHERE id=ANY(%s)',(list(ids.values()),)).fetchone()==(0,))
        if retirement:
            def one(query,*args):
                return sql(query,args).fetchone()[0]

            def renewal(query,*args):
                with db.transaction():
                    sql('SET LOCAL ROLE webos_live_renewal')
                    assert sql('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()==(False,False)
                    result=one(query,*args)
                    sql('RESET ROLE')
                    return result

            def ordinals(row):
                return [r[0] for r in sql('SELECT ordinal FROM webos_files.revision '
                    'WHERE (subject,id)=(%s,%s) ORDER BY ordinal',(manager[0],row[0]))]

            def with_attachment(doc, entry, label, raw):
                path=f"invoicing-data/attachments/{entry['id'].replace('-','')}/{label}.txt"
                entry['attachments']=[dict(id=label,name=label+'.txt',type='text/plain',size=len(raw),path=path)]
                doc['files'][path]=base64.b64encode(raw).decode()

            source_name='Approved hours awaiting invoice.timesheet'
            customer=grocery['backup']['clients'][0]['id']
            work=timesheet['backup']['projects'][0]['id']
            local_name='Private issued evidence.invoicebook'
            invoice_bytes=('Original billing evidence '+uuid4().hex).encode()
            private_bytes=('Unsigned invoice draft '+uuid4().hex).encode()
            owner_id=manager[0]
            one('SELECT webos_credit.finish_signup(%s)',owner_id)

            def make_due(offset=60):
                return one('UPDATE webos_credit.account_lifetime SET paid_through='
                           'floor(extract(epoch FROM clock_timestamp()))-%s WHERE subject=%s RETURNING paid_through',offset,owner_id)

            due=make_due(120)

            def process_due():
                return renewal('SELECT webos_credit.process_due(%s,%s)',owner_id,due)

            def trial_balance():
                return one("SELECT sum(balance) FROM webos_ledger.wallets WHERE subject=%s AND bucket='trial'",owner_id)

            check('Pending Accounting delivery does not prevent a funded renewal',process_due()=='renewed' and trial_balance()==9800)
            charge_id=str(uuid4())
            one("SELECT webos_ledger.reserve_charge(%s,%s,9601,'Synthetic prior charge')",charge_id,owner_id)
            one("SELECT webos_ledger.finish_charge(%s,%s,'posted')",charge_id,owner_id)
            due=make_due()
            check('Pending Accounting alone defers an exhausted account’s retirement',process_due()=='deferred')
            with session(manager):
                time_source=save(source_name,timesheet)
                if catalog:
                    approval=one('SELECT webos_time.review_catalog_work(%s,%s,%s,true)',team,time_source[0],ref(time_source))
                    time_route=one('SELECT webos_invoice.route_timesheet_project(%s,%s,%s,%s,NULL,%s,%s,%s,%s)',
                        team,time_source[0],ref(time_source),work,undo_edition[0],ref(undo_edition),customer,'USD')
                else:
                    approval=one('SELECT webos_time.review_work(%s,%s,%s,true)',team,[source_name],ref(time_source))
                    time_route=one('SELECT webos_invoice.route_time(%s,%s,%s,%s,%s,%s,%s,%s)',
                        team,[source_name],ref(time_source),work,[inv],ref(undo_edition),customer,'USD')
                assert [r['amountCents'] for r in approval['entries']]==['5000','7500']

                dormant_name='Unissued accounting connection.invoicebook'
                dormant=deepcopy(simulated)
                dormant['projectId']=uuid4().hex
                no_posting=save(dormant_name,dormant)
                orphan_route=config(no_posting,latest(dest),dormant_name)

                clear=deepcopy(simulated)
                clear['projectId']=uuid4().hex
                unissued=deepcopy(clear)
                draft=deepcopy(issued)
                draft['status']='draft'
                unissued['backup']['docs']['2026']=[draft]
                local_first=save(local_name,unissued)
                sent=deepcopy(unissued)
                doc=sent['backup']['docs']['2026'][0]
                doc['status']='sent'
                with_attachment(sent,doc,'signed-evidence',invoice_bytes)
                local_sent=save(local_name,sent,local_first)
                local_paid_doc=deepcopy(sent)
                local_paid_doc['backup']['docs']['2026'][0]['payments']=[receipt(1,40,40,'2026-11-07','Signed direct receipt')]
                local_paid=save(local_name,local_paid_doc,local_sent)
                mixed=deepcopy(local_paid_doc)
                unshared=dict(draft,id='private-draft',number='UNSENT-01')
                with_attachment(mixed,unshared,'private-note',private_bytes)
                mixed['backup']['docs']['2026'].append(unshared)
                local_latest=save(local_name,mixed,local_paid)
                reject('Files role cannot run Invoicing retirement cleanup','42501',lambda:one(
                       'SELECT webos_invoice.purge_private_project(%s,%s)',manager[0],local_latest[0]))

            check('An exhausted owner stays active while Accounting and time deliveries are pending',process_due()=='deferred'
                  and not one('SELECT disabled FROM webos_identity.account WHERE subject=%s',owner_id)
                  and not one('SELECT EXISTS(SELECT FROM webos_ledger.retired WHERE subject=%s)',owner_id)
                  and trial_balance()==199)
            with session(worker):
                check('The grant holder cannot post for the billed project owner',advance() is None
                      and one('SELECT webos_invoice.advance_time()') is None)
            with session(manager):
                check('The still-active owner delivers the pending Accounting reversal only once',
                      advance()==0 and advance() is None and len(commands())==6)
            check('Pending time alone still defers retirement',process_due()=='deferred')
            with session(manager):
                check('The same owner delivers the approved time once on its original route',
                      one('SELECT webos_invoice.advance_time()')==0 and one('SELECT webos_invoice.advance_time()') is None)
                last_shared=latest(inv)
                last_ledger=latest(dest)
            check('The next renewal retires exactly once after both consumers have finished',
                  process_due()=='retiring' and process_due()=='skipped')
            swept=renewal('SELECT webos_credit.purge_retired_files(%s)',owner_id)
            assert (swept['removed'],swept['preserved'],swept['deferred'])==(1,5,0),swept
            sql('SET CONSTRAINTS ALL IMMEDIATE')
            sql('SET CONSTRAINTS ALL DEFERRED')
            check('Only issued and paid local editions survive and the unsent private attachment is removed',
                  ordinals(local_latest)==[local_sent[1],local_paid[1]]
                  and not one('SELECT EXISTS(SELECT FROM webos_files.content WHERE digest=%s)',sha256(private_bytes).hexdigest())
                  and one('SELECT bytes FROM webos_files.content WHERE digest=%s',sha256(invoice_bytes).hexdigest())==invoice_bytes)
            check('The unused Accounting mapping, route and invoice book are removed',not ordinals(no_posting)
                  and not one('SELECT EXISTS(SELECT FROM webos_accounting.route WHERE route=%s)',orphan_route)
                  and not one('SELECT EXISTS(SELECT FROM webos_invoice.ledger_origin WHERE (owner_subject,item)=(%s,%s))',owner_id,no_posting[0]))
            check('A private import with an issued invoice retains its accepted historical edition',ordinals(copy)==[copy[1]])
            for row in (local_sent,local_paid,last_shared,last_ledger,undo_edition,copy):
                body=one('SELECT webos_files.revision_bytes(%s,%s,%s)',owner_id,*row[:2])
                assert row[2:4]==(sha256(body).hexdigest(),len(body)),row
            checks.append('Issued evidence, billing receipt editions and destination books preserve their exact digests')
            check('Both time receipts and all six Accounting deliveries still point to their original events',
                  one('SELECT count(*) FROM webos_invoice.time_delivery WHERE route=%s',time_route)==2
                  and one('SELECT count(*) FROM webos_accounting.delivery d JOIN webos_accounting.event e USING(event) WHERE e.route=%s',route)==6)
            retry=renewal('SELECT webos_credit.purge_retired_files(%s)',owner_id)
            check('A repeated cleanup removes no further records',retry==dict(
                  removed=0,directories=0,content=0,preserved=swept['preserved'],deferred=0))
            with session(worker):
                recovery_name='Read-only billing history.invoicebook'
                take(shared,recovery_name)
                check('The existing grantee can take the exact archived invoice book',latest(recovery_name)[2]==last_shared[2])
                reject('Prior edit access cannot post to an archived invoice book','42501',lambda:submit(shared,'Worker.invoicebook',newcopy,ref(last_shared)))
            with session(outside):
                reject('The unrelated account cannot take the archived invoice book','42501',lambda:take(shared,'Unrelated.invoicebook'))
            with session(manager,ready=False):
                reject('The former signer cannot reopen the invoice home after expiry','42501',lambda:one('SELECT webos_files.open_home()'))
            sql('SET CONSTRAINTS ALL IMMEDIATE')
        db.rollback()
    return {'catalog':catalog,'count':len(checks),'checks':checks}
