"""Authorize Invoicing through the existing signed WebOS Files principal."""
import base64
import json
import re
from datetime import date
from decimal import Decimal
from uuid import UUID

from aiohttp import web
import psycopg
from psycopg.types.json import Jsonb

from webos_storage.policy import Denied, exact, integer, parts
from webos_storage.team_projects import TEAM_CATALOG_FIELDS, TEAM_FIELDS, dispatch_project


MAX_PROJECT_BYTES = 32 * 1024 * 1024
PROJECT_FIELDS = {
    'project-list': ('after',),
    'project-open': ('project', 'expectedRevision'),
    'project-save': ('project', 'title', 'expectedRevision', 'data'),
}
ASSESSMENT_FIELDS = {
    'assessment-list': (),
    'assessment-open': ('target',),
    'assessment-sources': ('town','project','revision'),
    'assessment-create': ('target','town','project','revision','book','property','unit','liable','kind','basis',
                          'quantity','rate','starts','ends','due'),
    'assessment-adjust': ('target','requestId','amount','reason'),
    'assessment-draft': ('target','project','revision'),
    'assessment-collect': ('target','reference'),
}
ASSESSMENT_READS = ('assessment-list', 'assessment-open', 'assessment-sources')
ASSESSMENT_ERRORS = {'WA403': web.HTTPForbidden, 'WA409': web.HTTPConflict, 'WA422': web.HTTPUnprocessableEntity}
ASSESSMENT_TEXT = {'book':64, 'property':64, 'unit':64, 'kind':4, 'basis':400, 'reason':400, 'reference':128}
ROYALTY_FIELDS = {
    'royalty-list': (),
    'royalty-details': ('grant',),
    'royalty-grant-options': ('business', 'project', 'revision'),
    'royalty-offer': ('grant', 'business', 'project', 'revision', 'terms'),
    'royalty-accept': ('grant', 'business', 'digest'),
    'royalty-original': ('grant', 'report'),
    'royalty-sources': ('grant', 'project', 'revision'),
    'royalty-submit': ('grant', 'report', 'project', 'revision', 'period', 'quantity', 'file'),
    'royalty-review': ('grant', 'report', 'decision', 'quantity', 'note'),
    'royalty-draft': ('grant', 'report', 'project', 'revision'),
    'royalty-collect': ('grant', 'report', 'reference'),
}
ROYALTY_READS = {'royalty-list', 'royalty-details', 'royalty-grant-options', 'royalty-original', 'royalty-sources'}
ROYALTY_TEXT = {'contract':128, 'document':128, 'site':120, 'unit':24, 'file':300, 'note':600}
REFUND_FIELDS = {
    'refund-list': (),
    'refund-details': ('id',),
    'refund-choices': ('reference',),
    'refund-file': ('id', 'allocation', 'title', 'reason'),
    'refund-propose': ('id', 'principal', 'terms'),
    'refund-decide': ('id', 'accepted'),
    'refund-apply': ('id', 'revision', 'reference'),
    'refund-journal': ('id', 'party', 'project', 'revision', 'book', 'entry'),
    'refund-correction': ('reference',),
}
REFUND_READS = {'refund-list', 'refund-details', 'refund-choices', 'refund-correction'}
REFUND_TEXT = {'title':120, 'reason':2000, 'terms':600, 'book':160, 'entry':160}


def identifier(value):
    try:
        if isinstance(value, str) and str(UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise Denied('Expected an immutable project or business ID')


def project_revision(project, value):
    if not isinstance(value, str) or not re.fullmatch(re.escape(project) + r'\.[1-9][0-9]{0,18}', value):
        raise Denied('Expected the accepted project revision')


def receipt(row):
    item, title, revision, digest, size = row[:5]
    return {'id':str(item), 'title':title, 'acceptedRevision':revision, 'sha256':digest, 'bytes':size}


def notify(store, principal):
    if store.on_project_activity:
        store.on_project_activity(principal)


def assessment_value(request, field):
    value = request[field]
    if field in ('target','town','project','requestId'):
        return UUID(identifier(value))
    if field == 'revision':
        project_revision(identifier(request['project']), value)
        return value
    if field == 'liable':
        if not isinstance(value, str) or not value.startswith('user:'):
            raise Denied('Choose the liable WebOS account')
        return 'user:' + identifier(value[5:])
    if field in ('quantity','rate','amount'):
        return integer(value, -90_071_992_547_409 if field == 'amount' else 1, 90_071_992_547_409)
    if field in ('starts','ends','due'):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise Denied('Choose a valid assessment date')
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise Denied('Choose a valid assessment date') from None
    if field == 'unit' and value is None:
        return None
    if not isinstance(value, str) or value.strip() != value or not 0 < len(value) <= ASSESSMENT_TEXT[field]:
        raise Denied('Check the town assessment form')
    return value


def assessment_request(store, principal, request):
    operation = request['operation']
    fields = ASSESSMENT_FIELDS[operation]
    exact(request, ('resource', 'operation', *fields))
    args = tuple(assessment_value(request, field) for field in fields)
    function = operation.replace('-', '_')
    parameters = ','.join('%s' for _ in fields)
    transaction = store.tree if operation in ASSESSMENT_READS else store.mutation
    with transaction(principal) as db:
        result, = db.execute(f'SELECT webos_invoice.{function}({parameters})', args).fetchone()
    if operation in ('assessment-draft','assessment-collect'):
        notify(store, principal)
    return result


def royalty_value(request, field):
    value = request[field]
    if field == 'report' and value is None and request['operation'] == 'royalty-original':
        return None
    if field in ('grant', 'report', 'business', 'project'):
        return UUID(identifier(value))
    if field == 'revision':
        project_revision(identifier(request['project']), value)
        return value
    if field in ('operator', 'reviewer'):
        if not isinstance(value, str) or not value.startswith('user:'):
            raise Denied('Choose the named WebOS account')
        return 'user:' + identifier(value[5:])
    if field in ('pdf', 'digest'):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
            raise Denied('Choose the original concession terms')
        return value
    if field == 'terms':
        fields = ('operator', 'reviewer', 'site', 'unit', 'contract', 'document', 'pdf')
        exact(value, fields)
        return Jsonb({key: royalty_value(value, key) for key in fields})
    if field == 'period':
        if isinstance(value, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}', value):
            try:
                return date.fromisoformat(value + '-01')
            except ValueError:
                pass
        raise Denied('Choose the measured month')
    if field == 'decision':
        if value not in ('accepted', 'returned'):
            raise Denied('Choose a review decision')
        return value
    if field == 'quantity':
        if request.get('decision') == 'returned':
            if value is None:
                return None
            raise Denied('Record the reason for the returned report')
        if isinstance(value, str) and re.fullmatch(r'[0-9]{1,11}(?:\.[0-9]{1,3})?', value):
            units = int(Decimal(value) * 1000)
            if units > 0:
                return units
        raise Denied('Enter a positive measured quantity with up to three decimal places')
    if field == 'reference':
        if not isinstance(value, str) or not re.fullmatch(r'transfer:[a-f0-9]{64}', value):
            raise Denied('Paste the signed royalty transfer reference from Ledger')
        return value
    if (not isinstance(value, str) or value != value.strip() or not 1 <= len(value) <= ROYALTY_TEXT[field]
            or re.search(r'[\x00-\x1f\x7f]', value)):
        raise Denied('Check the concession royalty form')
    return value


def royalty_request(store, principal, request):
    operation = request['operation']
    fields = ROYALTY_FIELDS[operation]
    exact(request, ('resource', 'operation', *fields))
    args = tuple(royalty_value(request, field) for field in fields)
    function = operation.replace('-', '_')
    parameters = ','.join('%s' for _ in fields)
    transaction = store.tree if operation in ROYALTY_READS else store.mutation
    with transaction(principal) as db:
        result, = db.execute(f'SELECT webos_invoice.{function}({parameters})', args).fetchone()
    if operation in ('royalty-draft', 'royalty-collect'):
        notify(store, principal)
    return result


def project_request(store, principal, request):
    operation = request['operation']
    exact(request, ('resource', 'operation', *PROJECT_FIELDS[operation]))
    if operation == 'project-list':
        after = request['after']
        with store.tree(principal) as db:
            rows = db.execute('SELECT * FROM webos_invoice.list_projects(%s)',
                              (None if after is None else identifier(after),)).fetchall()
        return {'projects':[receipt(row) for row in rows[:64]], 'next':str(rows[63][0]) if len(rows)>64 else None}
    project = identifier(request['project'])
    expected = request['expectedRevision']
    if expected is not None:
        project_revision(project, expected)
    if operation == 'project-open':
        with store.tree(principal) as db:
            row = db.execute('SELECT * FROM webos_invoice.open_project(%s,%s)', (project,expected)).fetchone()
        return {**receipt(row), 'data':base64.b64encode(row[5]).decode('ascii')}

    title, encoded = request['title'], request['data']
    if not isinstance(title,str) or title != title.strip() or not 1 <= len(title) <= 120:
        raise Denied('Expected an invoice book name')
    if not isinstance(encoded,str) or not 0 < len(encoded) <= 4*((MAX_PROJECT_BYTES+2)//3):
        raise Denied('Expected a bounded invoice book')
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise Denied('Invalid invoice book encoding') from None
    with store.mutation(principal) as db:
        row = db.execute('SELECT * FROM webos_invoice.save_project(%s,%s,%s,%s)',(project,title,expected,data)).fetchone()
    notify(store,principal)
    return receipt(row)


def cc_settlement(store, principal, request):
    op = request['operation']
    selector = 'project' if 'project' in request else 'path'
    fields = ('resource', 'operation', 'reference')
    if op == 'cc-apply':
        fields += (selector, 'revision', 'invoice', 'principal', 'value', 'terms')
    exact(request, fields)
    reference = request['reference']
    if not isinstance(reference, str) or not re.fullmatch(r'transfer:[a-f0-9]{64}', reference):
        raise Denied('Paste the transfer reference from Ledger')
    if op == 'cc-status':
        with store.tree(principal) as db:
            result, = db.execute('SELECT webos_invoice.cc_status(%s)', (reference,)).fetchone()
        return result

    catalog = selector == 'project'
    project = identifier(request['project']) if catalog else None
    path = None if catalog else list(parts(request['path']))
    revision = request['revision']
    if catalog:
        project_revision(project, revision)
    elif not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9-]{36}\.[1-9][0-9]{0,18}', revision):
        raise Denied('Expected the accepted project revision')
    invoice, principal_cc, value, terms = (request[key] for key in ('invoice', 'principal', 'value', 'terms'))
    if not isinstance(invoice, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', invoice):
        raise Denied('Choose an issued invoice')
    if (not isinstance(principal_cc, str) or not re.fullmatch(r'[1-9][0-9]{0,18}', principal_cc)
            or int(principal_cc) > 9000000000000000000):
        raise Denied('Enter the whole CC principal applied to the invoice')
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,14}(?:\.[0-9]{1,2})?', value):
        raise Denied('Enter the amount applied in the invoice currency')
    if not isinstance(terms, str) or not 1 <= len(terms) <= 600 or terms != terms.strip():
        raise Denied('Enter the settlement terms')
    with store.mutation(principal) as db:
        accepted, = db.execute('SELECT webos_invoice.apply_cc(%s,%s,%s,%s,%s,%s,%s::numeric,%s)',
                               (path, project, revision, invoice, reference, int(principal_cc), value, terms)).fetchone()
    notify(store, principal)
    return {'acceptedRevision': accepted}


def refund_value(request, field):
    value = request[field]
    if field in ('id', 'allocation', 'project'):
        return UUID(identifier(value))
    if field == 'reference':
        pattern = r'[A-Za-z0-9:/._-]{1,180}' if request['operation']=='refund-correction' else r'transfer:[a-f0-9]{64}'
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise Denied('Paste the exact Ledger reference')
    elif field == 'revision':
        if 'project' in request:
            project_revision(identifier(request['project']), value)
        elif not isinstance(value, str) or not re.fullmatch(r'[a-f0-9-]{36}\.[1-9][0-9]{0,18}', value):
            raise Denied('Reopen the accepted invoice book')
    elif field == 'principal':
        if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]{0,18}', value) or int(value)>9000000000000000000:
            raise Denied('Enter the whole CC refund principal')
        return int(value)
    elif field == 'accepted':
        if type(value) is not bool:
            raise Denied('Choose a resolution decision')
    elif field == 'party':
        if value not in ('merchant', 'customer'):
            raise Denied('Choose the party keeping this book')
    elif not isinstance(value, str) or not 1 <= len(value) <= REFUND_TEXT[field] or value != value.strip():
        raise Denied('Enter the refund case terms and source references')
    return value


def refund_request(store, principal, request):
    operation = request['operation']
    fields = REFUND_FIELDS[operation]
    exact(request, ('resource', 'operation', *fields))
    values = tuple(refund_value(request, field) for field in fields)
    transaction = store.tree if operation in REFUND_READS else store.mutation
    command = operation.replace('-', '_')
    args = ','.join('%s' for _ in fields)
    with transaction(principal) as db:
        try:
            data, = db.execute(f'SELECT webos_invoice.{command}({args})', values).fetchone()
        except psycopg.Error as error:
            public = {'42501': web.HTTPForbidden, '22023': web.HTTPBadRequest, 'WF409': web.HTTPConflict,
                      'WF404': web.HTTPNotFound}.get(error.sqlstate)
            if public is None:
                raise
            raise public(text=error.diag.message_primary) from error
    if operation in ('refund-apply','refund-journal'):
        notify(store, principal)
    return data


def dispatch(store, principal, request):
    if principal.kind != 'registered' or request.get('resource') != 'invoicing':
        raise Denied('Sign in for managed invoice books')
    operation = request.get('operation')
    if not isinstance(operation, str):
        raise Denied('Expected an Invoicing command')
    if operation in REFUND_FIELDS:
        return refund_request(store, principal, request)
    if operation in ASSESSMENT_FIELDS or operation in ROYALTY_FIELDS or operation in ('cc-status', 'cc-apply'):
        if operation in ASSESSMENT_FIELDS:
            handler = assessment_request
        elif operation in ROYALTY_FIELDS:
            handler = royalty_request
        else:
            handler = cc_settlement
        try:
            return handler(store, principal, request)
        except psycopg.Error as error:
            public = ASSESSMENT_ERRORS.get(error.sqlstate)
            if public is None:
                raise
            raise public(text=error.diag.message_primary) from error
    if operation in PROJECT_FIELDS:
        try:
            return project_request(store, principal, request)
        except psycopg.Error as error:
            if error.sqlstate not in ('WM409', 'WA409'):
                raise
            raise web.HTTPConflict(text=error.diag.message_primary) from error
    if operation in TEAM_FIELDS or operation in TEAM_CATALOG_FIELDS:
        result = dispatch_project(store, principal, request, app='invoicing', catalog_projects=True)
        if operation == 'team-app-submit':
            notify(store, principal)
        return result

    catalog = 'project' in request
    destination_catalog = 'destinationProject' in request
    timesheet_catalog = 'sourceProject' in request
    selector = 'project' if catalog else 'path'
    fields = ('resource', 'operation', 'business', selector)
    if operation == 'route-time':
        fields += ('revision', 'sourceProject' if timesheet_catalog else 'sourcePath',
                   'sourceRevision', 'workProject', 'customer', 'currency')
    elif operation == 'ledger-route':
        destination_selector = 'destinationProject' if destination_catalog else 'destination'
        fields += ('revision', destination_selector, 'destinationRevision', 'destinationBook', 'currency',
                   'accounts', 'referenceDomain')
    elif operation not in ('time-status', 'ledger-status'):
        raise Denied('Unknown Invoicing command')
    exact(request, fields)
    business = identifier(request['business'])
    source = identifier(request['project']) if catalog else list(parts(request['path']))
    with store.tree(principal) as db:
        if operation == 'time-status':
            query = ('SELECT webos_invoice.catalog_time_status(%s,%s)' if catalog else
                     'SELECT webos_invoice.time_status(%s,%s)')
            routes, = db.execute(query, (business, source)).fetchone()
            return {'routes': routes}
        if operation == 'ledger-status':
            query = ('SELECT webos_invoice.catalog_ledger_status(%s,%s)' if catalog else
                     'SELECT webos_invoice.ledger_status(%s,%s)')
            routes, = db.execute(query, (business, source)).fetchone()
            return {'routes': routes}
        if catalog:
            project_revision(source, request['revision'])
        if operation == 'ledger-route':
            return ledger_route(db, request, business, source, catalog, destination_catalog)
        for field in ('revision', 'sourceRevision', 'workProject', 'customer', 'currency'):
            if not isinstance(request[field], str) or not 1 <= len(request[field]) <= 128:
                raise Denied('Expected an accepted revision and billing selection')
        fields = (request['sourceRevision'], request['workProject'])
        destination = (request['revision'], request['customer'], request['currency'])
        if timesheet_catalog:
            timesheet = identifier(request['sourceProject'])
            project_revision(timesheet, request['sourceRevision'])
            route, = db.execute('SELECT webos_invoice.route_timesheet_project(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                (business, timesheet, *fields, None if catalog else source, source if catalog else None,
                 *destination)).fetchone()
        else:
            query = ('SELECT webos_invoice.route_catalog_time(%s,%s,%s,%s,%s,%s,%s,%s)' if catalog else
                     'SELECT webos_invoice.route_time(%s,%s,%s,%s,%s,%s,%s,%s)')
            route, = db.execute(query, (business, list(parts(request['sourcePath'])), *fields,
                                       source, *destination)).fetchone()
    return {'route': str(route)}


def ledger_route(db, request, business, source, catalog, destination_catalog):
    revision, dest_revision, book, currency = (
        request[key] for key in ('revision', 'destinationRevision', 'destinationBook', 'currency')
    )
    if any(not isinstance(value, str) or not 1 <= len(value) <= 128
           for value in (revision, dest_revision, book, currency)):
        raise Denied('Expected both accepted revisions and an Accounting book')
    accounts = request['accounts']
    if not isinstance(accounts, dict) or set(accounts) != {'bank', 'receivable', 'revenue', 'tax', 'bad-debt'} or any(
        not isinstance(value, str) or not 1 <= len(value) <= 128 for value in accounts.values()
    ):
        raise Denied('Expected Accounting account mappings')
    domain = request['referenceDomain']
    if domain is not None and (not isinstance(domain, str) or not 1 <= len(domain.strip()) <= 120
                               or domain.strip() != domain):
        raise Denied('Expected a bank reference domain')
    if destination_catalog:
        destination = identifier(request['destinationProject'])
        project_revision(destination, dest_revision)
    else:
        destination = list(parts(request['destination']))
    if catalog or destination_catalog:
        route, = db.execute('SELECT webos_invoice.route_catalog_ledger(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)', (
            business, None if catalog else source, source if catalog else None, revision,
            None if destination_catalog else destination, destination if destination_catalog else None,
            dest_revision, book, currency, json.dumps(accounts), domain,
        )).fetchone()
    else:
        route, = db.execute('SELECT webos_invoice.route_ledger(%s,%s,%s,%s,%s,%s,%s,%s,%s)', (
            business, source, revision, destination, dest_revision, book, currency, json.dumps(accounts), domain,
        )).fetchone()
    return {'route': str(route)}
