"""jpm, for a project's page: the open tasks of the place in jpm the project is linked to (a
project, chapter or task list there), and the places to pick from. Every call goes as the
signed-in user, with their own token: the login asks for tokens bound to settings.JPM_API_URL too,
so they carry the user's jpm roles. The gateway keeps no jpm credential.

Never answers 401: the frontend would take it for the gateway's own sign-in failing."""
import datetime
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

TIMEOUT = 5
SHOWN = 20          # tasks on the page; the rest are "n more in jpm"
FETCHED = 200       # open tasks asked for: jpm can't sort them, so the soonest due are picked here
PATHS = {'project': 'projects/', 'chapter': 'chapters/', 'task_list': 'task-lists/'}


class JpmError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _get(request, path, params=None, missing=None):
    """GET jpm's API as the user. `missing` is the message for a 404, when one means something."""
    try:
        response = requests.get(settings.JPM_API_URL + path, params=params, timeout=TIMEOUT,
                                headers={'Authorization': request.META.get('HTTP_AUTHORIZATION', ''),
                                         'Accept': 'application/json'})
    except requests.RequestException as e:
        logger.warning('jpm: %s', e.__class__.__name__)
        raise JpmError(502, 'jpm can’t be reached.') from None
    if response.status_code in (401, 403):
        raise JpmError(403, 'jpm didn’t accept your sign-in: sign out and in again.')
    if response.status_code == 404 and missing:
        raise JpmError(404, missing)
    if not response.ok:
        raise JpmError(502, f'jpm answered {response.status_code}.')
    try:
        return response.json()
    except ValueError:
        raise JpmError(502, 'jpm’s answer wasn’t JSON.') from None


def _rows(data):
    return data['results'] if isinstance(data, dict) else data


def _label(kind, row):
    """The place's path, as jpm names it: "Project", "Project / Chapter", "Project / Chapter / List"."""
    if kind == 'project':
        parts = [row.get('name')]
    elif kind == 'chapter':
        parts = [row.get('project_name'), row.get('name')]
    else:
        parts = [row.get('effective_project_name') or row.get('project_name'), row.get('chapter_name'), row.get('name')]
    return ' / '.join(p for p in parts if p)


def place(request, kind, pk):
    row = _get(request, f'{PATHS[kind]}{pk}/',
               missing='That place isn’t in jpm any more, or you can’t see it: link another one.')
    return {'kind': kind, 'id': pk, 'label': _label(kind, row)}


def open_tasks(request, kind, pk):
    """The place's open tasks (not done, not archived; inside its chapters and lists too), the
    soonest due first (none last), then by priority: {count, tasks}, at most SHOWN of them."""
    data = _get(request, 'tasks/', {kind: pk, 'done': 'false', 'archived': 'false', 'limit': FETCHED})
    rows = _rows(data)
    rows.sort(key=lambda t: (t.get('due_date') is None, t.get('due_date') or '',
                             t.get('priority_order') is None, t.get('priority_order') or 0, t.get('title', '')))
    today = datetime.date.today().isoformat()
    tasks = [{
        'id': t['id'],
        'title': t.get('title', ''),
        'status': t.get('status_name') or '',
        'priority': t.get('priority_name') or '',
        'assignee': t.get('assignee_name') or '',
        'due_date': t.get('due_date'),
        'late': bool(t.get('due_date')) and t['due_date'] < today,
    } for t in rows[:SHOWN]]
    count = data.get('count', len(rows)) if isinstance(data, dict) else len(rows)
    return {'count': count, 'tasks': tasks}


def places(request):
    """Every project, chapter and task list the user can see in jpm, archived ones left out, by path."""
    out = []
    for kind, path in PATHS.items():
        for row in _rows(_get(request, path, {'limit': 1000})):
            if not row.get('archived'):
                out.append({'kind': kind, 'id': row['id'], 'label': _label(kind, row)})
    return sorted(out, key=lambda p: p['label'].casefold())
