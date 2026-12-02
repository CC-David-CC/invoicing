"""Exercise stored invoice books using the signed Files role on a disposable database."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import base64
import json
import secrets
import time
from uuid import uuid4

import psycopg


def verify(database, fixtures, original, time_reference, *, catalog=False, source_catalog=False, registered=False):
    if database != 'webos_qa_invoice01' and not database.startswith(('webos_qa_invoice_ledger_catalog','webos_qa_time_catalog')) and not (
        registered and database == 'webos_qa_lantern_financing_verified01'
    ):
        raise ValueError('Use the isolated Invoicing database')
    checks = []
    with psycopg.connect(dbname=database) as db:
        db.execute("SET LOCAL statement_timeout='35s'")
        epochs = db.execute('SELECT t.epoch::text,a.epoch::text FROM webos_files.tree_authority t '
                            'CROSS JOIN webos_files.admission_authority a').fetchone()

        def check(label, result):
            assert result, label
            checks.append(label)

        if registered:
            db.execute("INSERT INTO webos_files.released_app VALUES('invoicing'),('time-tracking')")
            db.execute('INSERT INTO webos_teams.registered_access VALUES(true)')

        def account(*previews):
            subject, sid = 'user:'+str(uuid4()), str(uuid4())
            x, y = (secrets.token_urlsafe(32) for _ in range(2))
            db.execute('INSERT INTO webos_identity.account(subject,username,password_hash,created) VALUES(%s,%s,%s,1)',
                       (subject,'qainv'+uuid4().hex[:12],'unusable'))
            db.execute('INSERT INTO webos_identity.registered_session VALUES(%s,%s,%s,0,%s,%s,%s)',
                       (secrets.token_urlsafe(32),sid,subject,int(time.time())+900,x,y))
            if not registered:
                db.execute('INSERT INTO webos_teams.enrolled VALUES(%s)',(subject,))
                for app in previews:
                    db.execute('INSERT INTO webos_files.app_preview VALUES(%s,%s)',(app,subject))
            return subject,sid,x,y,*epochs

        @contextmanager
        def session(identity):
            with db.transaction():
                db.execute('SET LOCAL ROLE webos_live_files')
                for name,value in zip(('subject','session','key_x','key_y','tree_epoch','admission_epoch'),identity,strict=True):
                    db.execute('SELECT set_config(%s,%s,true)',('webos_files.'+name,value))
                assert db.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()==(False,False)
                if db.execute('SELECT webos_files.open_home()').fetchone()==('pending',):
                    db.execute("SELECT webos_files.finish_tree_home(ARRAY['Documents'])")
                yield
                db.execute('RESET ROLE')

        def edition(info):
            return f'{info[0]}.{info[1]}'

        ids = {}

        def project_id(name):
            return ids.setdefault(name, uuid4())

        def is_catalog(name):
            return catalog and name.endswith('.invoicebook')

        def save(name, project, previous=None):
            body = json.dumps(project,ensure_ascii=False,separators=(',',':')).encode()
            if source_catalog and name.endswith('.timesheet'):
                item, _, revision, digest, size = db.execute('SELECT * FROM webos_time.save_project(%s,%s,%s,%s)',
                    (project_id(name),name,edition(previous) if previous else None,body)).fetchone()
                return item, int(revision.rsplit('.',1)[1]), digest, size, True
            if is_catalog(name):
                item, title, revision, digest, size = db.execute(
                    'SELECT * FROM webos_invoice.save_project(%s,%s,%s,%s)',
                    (project_id(name),name,edition(previous) if previous else None,body)).fetchone()
                return item, int(revision.rsplit('.',1)[1]), digest, size, True
            row = db.execute('SELECT * FROM webos_files.accept_transfer(%s,%s,%s,%s,%s)',
                ([name], previous[2] if previous else None, body, sha256(body).hexdigest(),
                 edition(previous) if previous else None)).fetchone()
            assert row[4] is True
            return row

        def opened(name, info):
            if is_catalog(name):
                body, = db.execute('SELECT body FROM webos_invoice.open_project(%s,%s)',
                                   (project_id(name),edition(info))).fetchone()
            else:
                body, = db.execute('SELECT webos_files.open_generated(%s,%s,%s)',([name],*info[:2])).fetchone()
            assert sha256(body).hexdigest()==info[2] and len(body)==info[3]
            return json.loads(body)

        def reject(label, code, action):
            try:
                with db.transaction():
                    action()
            except psycopg.Error as failure:
                assert failure.sqlstate==code,(label, failure.sqlstate, str(failure))
            else:
                raise AssertionError(label)
            checks.append(label)

        owner=account('invoicing','time-tracking')
        worker=account('invoicing','time-tracking')
        ordinary=account()
        with session(owner):
            for name, book in fixtures.items():
                accepted=save(name+'.invoicebook',book)
                check(name+' reconstructs exactly',opened(name+'.invoicebook',accepted)==book)

            name='Grocery receipts.invoicebook'
            grocery=deepcopy(fixtures['Carrier grocery'])
            invoice=grocery['backup']['docs']['2026'][0]
            path='invoicing-data/attachments/inv107/pod1-Received.txt'
            invoice['attachments']=[dict(id='pod1',name='Received.txt',type='text/plain',size=len(original),path=path,addedAt=1796385600000)]
            grocery['files'][path]=base64.b64encode(original).decode()
            grocery['backup']['docs']['2025']=[]
            first=save(name,grocery)
            check('Original receipt attachment and empty year regenerate',opened(name,first)==grocery)
            updated=deepcopy(grocery)
            invoice=updated['backup']['docs']['2026'][0]
            invoice['payments']=[dict(id='receipt-1',number='RCT-0001',date='2026-12-19',amount=40,method='Bank transfer',
                note='SYNTHETIC-1',createdAt=1797681600000,receiptSnapshot=dict(currency='USD',invoiceNumber='INV-0001',total=96,paid=40,balance=56))]
            second=save(name,updated,first)
            check('Partial receipt and original issue survive save',opened(name,second)==updated)
            final=deepcopy(updated)
            invoice=final['backup']['docs']['2026'][0]
            invoice['payments'].append(dict(id='receipt-2',number='RCT-0002',date='2026-12-20',amount=56,method='Bank transfer',
                note='SYNTHETIC-2',createdAt=1797768000000,receiptSnapshot=dict(currency='USD',invoiceNumber='INV-0001',total=96,paid=96,balance=0)))
            paid=save(name,final,second)
            check('Two receipts settle exactly USD 96 against one invoice', opened(name,paid)==final)
            reject('Stale save denies lost updates','WF409',lambda:save(name,updated,second))
            reject('Files runtime role cannot read business facts directly','42501',
                   lambda:db.execute('SELECT * FROM webos_invoice.node'))
            for label, mutate in (
                ('Refuse a rewired issued receipt',lambda d,p:p['payments'][0].update(note='Different proof')),
                ('Refuse subcent payments',lambda d,p:p['payments'][1].update(amount=56.001)),
                ('Refuse a receipt with inconsistent totals',lambda d,p:p['payments'][1]['receiptSnapshot'].update(balance=5)),
                ('Refuse mismatched attachment bytes',lambda d,p:d['files'].update({path:'YQ=='})),
                ('Refuse the wrong project schema',lambda d,p:d.update(app='time-tracking')),
                ('Refuse an invoice in the wrong year',lambda d,p:p.update(issueDate='2025-05-01')),
                ('Refuse a missing customer',lambda d,p:p.update(clientId='other')),
                ('Refuse an external share',lambda d,p:p.update(shareToken='public')),
            ):
                bad=deepcopy(final)
                mutate(bad,bad['backup']['docs']['2026'][0])
                reject(label,'22023',lambda:save(name,bad,paid))
            check('Newer saved project still regenerates after failed writes',opened(name,paid)==final)
        with session(worker):
            reject('Worker does not inherit owner project access','WF404' if catalog else 'WF409',lambda:opened(name,paid))
        with session(ordinary):
            if registered:
                reject('An eligible unrelated account cannot read the owner’s project',
                       'WF404' if catalog else 'WF409',lambda:opened(name,paid))
                private_name='Ordinary.invoicebook'
                private=save(private_name,grocery)
                check('Ordinary account creates and reopens its own invoice book',opened(private_name,private)==grocery)
            else:
                reject('Ordinary account cannot create an invoice book','42501',lambda:save('Ordinary.invoicebook',grocery))
        check('No generated project bytes are stored in content',db.execute('SELECT count(*) FROM webos_files.revision r '
              'JOIN webos_files.content c USING(digest) WHERE r.subject=%s AND r.codec=%s',(owner[0],'invoicing/1-json-1')).fetchone()==(0,))
        check('Attachment bytes exist once with their original digest',db.execute('SELECT bytes FROM webos_files.content WHERE digest=%s',
              (sha256(original).hexdigest(),)).fetchone()==(original,))
        check('Receipt amount and dates are typed SQL facts',db.execute("SELECT count(*) FROM webos_invoice.node "
            "WHERE subject=%s AND item=%s AND path @> ARRAY['k:payments'] AND ((kind='money' AND path[cardinality(path)]='k:amount') "
            "OR kind='date') AND until IS NULL",(owner[0],paid[0])).fetchone()==(4,))

        business=uuid4()
        source_name='Carrier work.timesheet'
        destination='Carrier billing.invoicebook'
        work_id=time_reference['backup']['projects'][0]['id']
        destination_doc=deepcopy(fixtures['Carrier grocery'])
        destination_doc['backup']['clients'].append(dict(id='carrier',name='Hedgerow Honey'))
        with session(owner):
            db.execute('SELECT webos_teams.create_business(%s,%s)',(business,'Synthetic carrier business'))
            db.execute('SELECT webos_teams.set_worker(%s,%s,true)',(business,worker[0]))
            source=save(source_name,time_reference)
            dest=save(destination,destination_doc)
            def approve(info):
                if source_catalog:
                    return db.execute('SELECT webos_time.review_catalog_work(%s,%s,%s,true)',
                        (business,info[0],edition(info))).fetchone()[0]
                return db.execute('SELECT webos_time.review_work(%s,%s,%s,true)',(business,[source_name],edition(info))).fetchone()[0]
            approval=approve(source)
            check('Signed approval starts with two events',sorted(r['deltaCents'] for r in approval['entries'])==['5000','7500'])
            def advance():
                return db.execute('SELECT webos_invoice.advance_time()').fetchone()[0]
            def route(info,client='carrier'):
                if source_catalog:
                    return db.execute('SELECT webos_invoice.route_timesheet_project(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                        (business,source[0],edition(source),work_id,None if catalog else [destination],
                         project_id(destination) if catalog else None,edition(info),client,'USD')).fetchone()[0]
                if catalog:
                    return db.execute('SELECT webos_invoice.route_catalog_time(%s,%s,%s,%s,%s,%s,%s,%s)',
                        (business,[source_name],edition(source),work_id,project_id(destination),edition(info),client,'USD')).fetchone()[0]
                return db.execute('SELECT webos_invoice.route_time(%s,%s,%s,%s,%s,%s,%s,%s)',
                    (business,[source_name],edition(source),work_id,[destination],edition(info),client,'USD')).fetchone()[0]
            def status():
                if catalog:
                    return db.execute('SELECT webos_invoice.catalog_time_status(%s,%s)',
                        (business,project_id(destination))).fetchone()[0][0]
                return db.execute('SELECT webos_invoice.time_status(%s,%s)',(business,[destination])).fetchone()[0][0]
            def latest():
                if catalog:
                    item, revision, digest, size = db.execute(
                        'SELECT id,revision,digest,size FROM webos_invoice.open_project(%s,NULL)',
                        (project_id(destination),)).fetchone()
                    return item, int(revision.rsplit('.',1)[1]), digest, size
                return db.execute('SELECT id,ordinal,digest,size FROM webos_files.file_info(%s)',([destination],)).fetchone()

            check('Approved work waits for an explicit route',advance() is None)
            reject('Cannot map work to an absent customer','22023',lambda:route(dest,'absent'))
            route_id=route(dest)
            check('Repeating the manager setup returns the original route',route(dest)==route_id)
            check('Two accepted events await delivery',status()['pending']==2)
            # A transient destination failure must leave the source outbox
            # alone. A later attempt gets the same two source decisions.
            unavailable=deepcopy(destination_doc)
            unavailable['backup']['clients'][-1]['deletedAt']='2026-12-01T00:00:00Z'
            hidden=save(destination,unavailable,dest)
            check('A retired billing customer puts delivery on retry',advance()==0 and status()['issue'] is not None)
            check('Pending events leave the destination revision intact',latest()[:3]==hidden[:3])
            fixed=save(destination,destination_doc,hidden)
        db.execute("UPDATE webos_invoice.time_retry SET retry_after=clock_timestamp()-interval '1 second' WHERE event=ANY(%s::uuid[])",
                   ([row['eventId'] for row in approval['entries']],))
        with session(worker):
            reject('Worker cannot configure a manager-owned billing route','42501',lambda:route(fixed))
            check('Worker cannot consume another owner’s approved time',advance() is None)
        with session(ordinary):
            check('Ordinary account cannot consume the approved time',advance() is None)
        with session(owner):
            # Simulate interruption before the delivery transaction commits.
            class Interrupted(Exception):
                pass
            try:
                with db.transaction():
                    assert advance()==0
                    raise Interrupted
            except Interrupted:
                pass
            check('Interruption leaves no destination revision or receipt',latest()[:3]==fixed[:3] and status()['posted']==0)
            for _ in range(3):
                if advance() is None:
                    break
            posted=latest()
            body=opened(destination,posted)
            original_invoice=body['backup']['docs']['2026'][0]
            work_invoice=body['backup']['docs']['2027'][0]
            check('One carrier draft retains both exact charges and the grocery invoice remains separate',
                  work_invoice['clientId']=='carrier' and [r['rate'] for r in work_invoice['items']]==[50,75]
                  and original_invoice==destination_doc['backup']['docs']['2026'][0])
            report=status()
            check('Both original events have one receipt and one accepted destination revision',report['posted']==2
                  and report['pending']==0 and {r['revision'] for r in report['receipts']}=={edition(posted)}
                  and {r['eventId'] for r in report['receipts']}=={r['eventId'] for r in approval['entries']})
            check('Approving twice and retrying delivery leaves the draft unchanged',approve(source)==approval
                  and advance() is None and latest()==posted)
            check('Saving a portable copy cannot post more approval events',save('Unrouted copy.invoicebook',body)[4] and advance() is None)
            forged=deepcopy(body)
            forged['backup']['docs']['2027'][0]['items'][0]['rate']=51
            reject('A delivered billable line cannot be rewritten','WF409',lambda:save(destination,forged,posted))
            corrected=deepcopy(time_reference)
            corrected['backup']['entries']['2027-01'].clear()
            after=save(source_name,corrected,source)
            adjustment=approve(after)
            check('A removed work entry issues only a compensating delta',len(adjustment['entries'])==1
                  and adjustment['entries'][0]['deltaCents']=='-7500')
            check('Delivery posts the correction once',advance()==0 and advance() is None)
            closing=latest()
            bills=opened(destination,closing)['backup']['docs']['2027']
            check('Original approval remains exact beside its one credit draft',len(bills)==2 and bills[0]==work_invoice
                  and [line['rate'] for line in bills[1]['items']]==[-75] and status()['posted']==3)
        db.rollback()
    return {'catalog':catalog,'checks':checks,'count':len(checks)}
