"""Invoicing commands run under the signed-in subject's existing Files authority."""
import json
from uuid import UUID

from webos_storage.policy import Denied, exact, parts
from webos_storage.team_projects import TEAM_FIELDS, dispatch_project


def dispatch(store, principal, request):
    operation = request.get('operation')
    if not isinstance(operation, str):
        raise Denied('Expected an Invoicing command')
    if operation in TEAM_FIELDS:
        return dispatch_project(store, principal, request, app='invoicing')
    fields = ('resource', 'operation', 'business', 'path')
    if operation == 'route-time':
        fields += ('revision', 'sourcePath', 'sourceRevision', 'workProject', 'customer', 'currency')
    elif operation == 'ledger-route':
        fields += ('revision', 'destination', 'destinationRevision', 'destinationBook', 'currency', 'accounts', 'referenceDomain')
    elif operation not in ('time-status', 'ledger-status'):
        raise Denied('Unknown Invoicing command')
    exact(request, fields)
    business = request['business']
    try:
        if not isinstance(business, str) or str(UUID(business)) != business:
            raise ValueError
    except ValueError as error:
        raise Denied('Expected a business ID') from error
    destination = list(parts(request['path']))
    with store.tree(principal) as db:
        if operation == 'time-status':
            routes, = db.execute('SELECT webos_invoice.time_status(%s,%s)', (business, destination)).fetchone()
            return {'routes': routes}
        if operation == 'ledger-status':
            routes, = db.execute('SELECT webos_invoice.ledger_status(%s,%s)', (business, destination)).fetchone()
            return {'routes': routes}
        if operation == 'ledger-route':
            keys = ('revision', 'destinationRevision', 'destinationBook', 'currency')
            if any(not isinstance(request[k], str) or not 1 <= len(request[k]) <= 128 for k in keys):
                raise Denied('Expected both accepted revisions and an Accounting book')
            mapped = request['accounts']
            if not isinstance(mapped, dict) or set(mapped) != {'bank', 'receivable', 'revenue', 'tax', 'bad-debt'} or any(
                not isinstance(value, str) or not 1 <= len(value) <= 128 for value in mapped.values()
            ):
                raise Denied('Expected Accounting account mappings')
            domain = request['referenceDomain']
            if domain is not None and (not isinstance(domain, str) or not 1 <= len(domain.strip()) <= 120 or domain.strip() != domain):
                raise Denied('Expected a bank reference domain')
            route, = db.execute('SELECT webos_invoice.route_ledger(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                (business, destination, request['revision'], list(parts(request['destination'])), request['destinationRevision'],
                 request['destinationBook'], request['currency'], json.dumps(mapped), domain)).fetchone()
            return {'route': str(route)}
        for field in ('revision', 'sourceRevision', 'workProject', 'customer', 'currency'):
            if not isinstance(request[field], str) or not 1 <= len(request[field]) <= 128:
                raise Denied('Expected an accepted revision and billing selection')
        route, = db.execute('SELECT webos_invoice.route_time(%s,%s,%s,%s,%s,%s,%s,%s)',
                            (business, list(parts(request['sourcePath'])), request['sourceRevision'], request['workProject'],
                             destination, request['revision'], request['customer'], request['currency'])).fetchone()
    return {'route': str(route)}
