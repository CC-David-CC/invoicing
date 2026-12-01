"""Invoicing commands run under the signed-in subject's existing Files authority."""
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
    elif operation != 'time-status':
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
        for field in ('revision', 'sourceRevision', 'workProject', 'customer', 'currency'):
            if not isinstance(request[field], str) or not 1 <= len(request[field]) <= 128:
                raise Denied('Expected an accepted revision and billing selection')
        route, = db.execute('SELECT webos_invoice.route_time(%s,%s,%s,%s,%s,%s,%s,%s)',
                            (business, list(parts(request['sourcePath'])), request['sourceRevision'], request['workProject'],
                             destination, request['revision'], request['customer'], request['currency'])).fetchone()
    return {'route': str(route)}
