"""The connector's tools: four reads and five writes over the catalog and the coding standards.

Plain synchronous functions on the ORM (server.py runs them in Django's thread). Every argument
names things by slug or name (names.py), and nothing a tool returns carries a database id:
Claude copies what it reads into its writes, and the user approves each write by reading its
arguments, so they must say "Rental shop", not "project 12".

Writes go through the same DRF serializers as the web forms, so they're validated the same way,
and each one is recorded as a CatalogChange with every changed field's value before and after.
Nothing is ever deleted here: technologies, services and repositories are added or removed one
by one (never replaced wholesale), so a session that knows only part of a project can't wipe
the rest.
"""
import contextvars
from collections import defaultdict
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent
from pydantic import Field

from catalog.models import (CatalogChange, Client, Dependency, Environment, Platform, PlatformKind, Project,
                            ProjectGroup, Repository, RepositoryHosting, Service, Technology, TechnologyCategory)
from catalog.serializers import (DependencySerializer, EnvironmentSerializer, ProjectSerializer,
                                 RepositorySerializer)
from domains.models import Domain
from monitoring import attention
from monitoring.models import UrlCheck
from standards import text as standards_text
from standards.models import ProjectFacts, sections_for
from . import names

RECENT_CHANGES = 5

# The user the current call acts for (server.py sets it around each call).
current_user = contextvars.ContextVar('connector_user', default=None)

ProjectStatus = Literal[tuple(Project.Status.values)]
EnvironmentKind = Literal[tuple(Environment.Kind.values)]
DependencyKind = Literal[tuple(Dependency.Kind.values)]
DependencyVia = Literal[tuple(Dependency.Via.values) + ('',)]

ProjectName = Annotated[str, Field(description='The project’s slug or name (get_catalog lists them).')]
Names = list[str] | None


def _max(model, field):
    """A text field's length limit, for the tools' schemas: a longer value is refused before
    the call, by its argument, and Claude sees the limit up front."""
    return model._meta.get_field(field).max_length


# Reads

def get_catalog() -> dict[str, Any]:
    """The catalog's vocabulary and every project on one line: the groups, platforms, clients,
    technologies (by category) and services that writes can name, the allowed values of the
    fixed fields, then each project with its group, status, client and environments. Read it
    first to know the exact names."""
    groups = list(ProjectGroup.objects.all())
    group_names = {g.slug: g.name for g in groups}
    kinds = dict(PlatformKind.objects.values_list('slug', 'name'))
    categories = dict(TechnologyCategory.objects.values_list('slug', 'name'))
    technologies = defaultdict(list)
    for t in Technology.objects.all():
        technologies[categories.get(t.category, t.category) or 'No category'].append(t.name)
    projects = Project.objects.select_related('client').prefetch_related(
        Prefetch('environments', queryset=Environment.objects.select_related('platform')))
    return {
        'groups': [{'name': g.name, 'slug': g.slug, **({'hidden': True} if g.hidden else {})} for g in groups],
        'project_statuses': Project.Status.values,
        'environment_kinds': Environment.Kind.values,
        'dependency_kinds': Dependency.Kind.values,
        'dependency_vias': dict(Dependency.Via.choices),
        'platforms': [f'{p.name} ({p.slug}): {kinds.get(p.kind, p.kind)}' for p in Platform.objects.all()],
        'repository_hostings': [f'{h.name} ({h.slug})' for h in RepositoryHosting.objects.all()],
        'clients': [c.name for c in Client.objects.all()],
        'technologies': dict(sorted(technologies.items())),
        'services': [f'{s.name} ({s.slug})' + (f': {s.kind}' if s.kind else '') for s in Service.objects.all()],
        'projects': [_project_line(p, group_names) for p in projects],
    }


def _project_line(p, group_names):
    head = f'{p.name} ({p.slug}) · {group_names.get(p.group, p.group)} · {p.status}'
    if p.client:
        head += f' · {p.client.name}'
    envs = []
    for e in p.environments.all():
        where = ', '.join(e.urls) or e.path
        envs.append(e.name + (' (planned)' if e.planned else '') + (f': {where}' if where else '')
                    + (f' on {e.platform.name}' if e.platform else ''))
    return head + (f' — {"; ".join(envs)}' if envs else '')


def search(query: Annotated[str, Field(description=(
        'A project’s name, a URL or domain, a repository’s name or remote, a local path (a folder '
        'inside a project finds it too) or a branch name. At least 2 characters.'))]) -> dict[str, Any]:
    """Find the projects a name, URL, domain, repository, path or branch belongs to, each with
    what matched. Use it to tell which project the folder or site you're working on is."""
    text = query.strip()
    if len(text) < 2:
        raise ToolError('Search needs at least 2 characters.')
    folded = text.casefold()
    host = _host(text)
    is_path = text.startswith(('/', '~'))

    def path_hit(path):
        return bool(path) and (folded in path.casefold() or (is_path and _inside(text, path)))

    found = []
    projects = Project.objects.select_related('client').prefetch_related(
        'environments', 'repositories', 'domains')
    for p in projects:
        matched = []
        if folded in p.name.casefold() or folded in p.slug or folded in p.description.casefold():
            matched.append('name')
        if p.client and folded in p.client.name.casefold():
            matched.append(f'client {p.client.name}')
        for e in p.environments.all():
            for url in e.urls:
                url_host = _host(url)
                if folded in url.casefold() or (host and url_host and (url_host == host or url_host.endswith('.' + host))):
                    matched.append(f'{e.name} URL {url}')
            if path_hit(e.path):
                matched.append(f'{e.name} path {e.path}')
            if e.branch and e.branch.casefold() == folded:
                matched.append(f'{e.name} branch {e.branch}')
        for r in p.repositories.all():
            if folded in r.name.casefold() or (r.remote_url and folded in r.remote_url.casefold()):
                matched.append(f'repository {r.name}')
            elif path_hit(r.local_path):
                matched.append(f'repository {r.name} at {r.local_path}')
        for d in p.domains.all():
            if host and (d.name == host or host.endswith('.' + d.name)):
                matched.append(f'domain {d.name}')
        if matched:
            found.append({'name': p.name, 'slug': p.slug, 'group': p.group, 'status': p.status,
                          'matched': list(dict.fromkeys(matched))})
    return {'projects': found}


def _host(text):
    """The host name in a URL or a bare domain, else ''."""
    text = text.strip()
    if ' ' in text or text.startswith(('/', '~')):
        return ''
    if '://' not in text:
        if '.' not in text.split('/', 1)[0]:
            return ''
        text = 'http://' + text
    try:
        return (urlsplit(text).hostname or '').rstrip('.')
    except ValueError:
        return ''


def _inside(path, folder):
    path, folder = path.rstrip('/'), folder.rstrip('/')
    return bool(folder) and (path == folder or path.startswith(folder + '/'))


def get_project(project: ProjectName) -> dict[str, Any]:
    """Everything about one project: its environments (URLs, platform, path, runtime, deploy,
    and each URL's live status), repositories, technologies, what it depends on and how it
    includes it (via, version, reference), what depends on it, services, links, domains, what
    needs attention, its latest changes, and the titles of the coding standards for it
    (get_standards has their text)."""
    p = names.project(project)
    p = (Project.objects.select_related('client')
         .prefetch_related('technologies', 'repositories', 'services', 'links', 'domains',
                           Prefetch('environments', queryset=Environment.objects.select_related('platform')),
                           Prefetch('dependencies', queryset=Dependency.objects.select_related('depends_on', 'environment')),
                           Prefetch('dependents', queryset=Dependency.objects.select_related('project', 'environment')))
         .get(pk=p.pk))
    live = defaultdict(list)
    for c in UrlCheck.objects.filter(environment__project=p):
        state = 'failing' if c.state == UrlCheck.State.UP and c.failing_since else c.state
        live[c.environment_id].append(_compact({
            'url': c.url, 'state': state, 'since': _when(c.failing_since or c.since),
            'answer': c.status_code, 'error': c.error,
            'certificate_expires': _when(c.tls_expires_at), 'certificate_error': c.tls_error,
        }))
    hosts = {_host(url) for e in p.environments.all() for url in e.urls} - {''}
    linked = {d.pk for d in p.domains.all()}
    domains = [d for d in Domain.objects.all() if d.pk in linked or any(d.covers(h) for h in hosts)]
    group = ProjectGroup.objects.filter(slug=p.group).first()
    hostings = dict(RepositoryHosting.objects.values_list('slug', 'name'))
    return _compact({
        'name': p.name,
        'slug': p.slug,
        'group': group.name if group else p.group,
        'status': p.status,
        'client': p.client.name if p.client else None,
        'description': p.description,
        'notes': p.notes,
        'notes_format': 'markdown' if p.notes_markdown else 'plain',
        'technologies': sorted(t.name for t in p.technologies.all()),
        'environments': [_compact({
            'name': e.name, 'kind': e.kind, 'planned': e.planned or None, 'urls': e.urls,
            'platform': e.platform.name if e.platform else None,
            'runtime': e.runtime, 'path': e.path, 'branch': e.branch, 'deploy': e.deploy,
            'health_checks': 'off (planned)' if e.planned else 'on' if e.checks_enabled else 'off',
            'notes': e.notes,
            'live': live.get(e.pk),
        }) for e in p.environments.all()],
        'repositories': [_compact({
            'name': r.name, 'slug': r.slug, 'hosting': hostings.get(r.hosting, r.hosting), 'remote': r.remote_url,
            'local_path': r.local_path, 'github': r.github_url, 'private': r.private,
            'archived': r.archived or None, 'notes': r.notes,
        }) for r in p.repositories.all()],
        'depends_on': [_compact({
            'project': f'{d.depends_on.name} ({d.depends_on.slug})', 'kind': d.kind, 'via': d.via,
            'version': d.version, 'reference': d.reference,
            'environment': d.environment.name if d.environment else None, 'notes': d.notes,
        }) for d in p.dependencies.all()],
        'used_by': [_compact({
            'project': f'{d.project.name} ({d.project.slug})', 'kind': d.kind, 'via': d.via,
            'version': d.version, 'environment': d.environment.name if d.environment else None,
        }) for d in p.dependents.all()],
        'services': [_compact({'name': s.name, 'kind': s.kind, 'url': s.url, 'account': s.account})
                     for s in p.services.all()],
        'links': [{'label': link.label, 'url': link.url} for link in p.links.all()],
        'domains': [_compact({'name': d.name, 'expires': d.expires_on.isoformat() if d.expires_on else None,
                              'auto_renew': d.auto_renew}) for d in domains],
        'needs_attention': [_compact({'severity': i['severity'], 'title': i['title'], 'detail': i['detail']})
                            for i in attention.items() if (i['project'] or {}).get('slug') == p.slug],
        'recent_changes': [change_line(c) for c in p.changes.all()[:RECENT_CHANGES]],
        'standards': [st.title for st in sections_for(ProjectFacts(p))[0]],
    })


def get_standards(
    project: Annotated[str | None, Field(description=(
        'A project’s slug or name: the sections for it (search finds the project of a folder or URL).'))] = None,
    technologies: Annotated[Names, Field(description=(
        'For a project not in the catalog yet: the technologies it uses (Django, Vue, WordPress…).'))] = None,
    section: Annotated[str | None, Field(description='One section’s slug or title, alone: that section in full.')] = None,
) -> TextContent:
    """The user's coding standards: how they want code written, secured, tested, documented
    and deployed in their projects. Before you write, change or review code in one of them,
    read the sections for it and follow them. With no argument: the list of sections. The
    answer is Markdown. Only the user changes the standards, in the web app."""
    if section is not None:
        if project or technologies:
            raise ToolError('Pass section alone: it reads one section, whatever the project.')
        return _markdown(standards_text.section(names.standard(section)))
    if project is None and not technologies:
        return _markdown(standards_text.index())
    known, unknown = [], []
    for value in technologies or ():
        found = names.existing_technology(value)
        if found is not None:
            known.append(found)
        elif value.strip():
            unknown.append(value.strip())
    p = names.project(project) if project else None
    return _markdown(standards_text.for_project(p, known, unknown))


def _markdown(text):
    return TextContent(type='text', text=text)


def change_line(change):
    who = change.username or 'someone'
    what = change.target + (f' {change.label}' if change.label else '')
    fields = ', '.join(f['field'] for f in change.fields)
    return f'{_when(change.at)} {who} {change.action} {what}' + (f': {fields}' if fields else '')


def _when(dt):
    return timezone.localtime(dt).isoformat(timespec='minutes') if dt else None


def _compact(data):
    """Without the empty values: shorter for Claude to read, and nothing is lost."""
    return {k: v for k, v in data.items() if v not in (None, '', [], {})}


# Writes

def _user():
    user = current_user.get()
    if user is None:
        raise ToolError('No signed-in user for this call.')
    return user


def project_snapshot(p):
    p = Project.objects.select_related('client').get(pk=p.pk)
    return {
        'name': p.name, 'slug': p.slug, 'group': p.group, 'status': p.status,
        'client': p.client.name if p.client else '',
        'description': p.description, 'notes': p.notes, 'notes_markdown': p.notes_markdown,
        'technologies': sorted(t.name for t in p.technologies.all()),
        'services': sorted(s.name for s in p.services.all()),
        'repositories': sorted(r.name for r in p.repositories.all()),
    }


def environment_snapshot(e):
    e = Environment.objects.select_related('platform').get(pk=e.pk)
    return {
        'name': e.name, 'kind': e.kind, 'urls': list(e.urls),
        'platform': e.platform.name if e.platform else '',
        'runtime': e.runtime, 'path': e.path, 'branch': e.branch, 'deploy': e.deploy,
        'planned': e.planned, 'checks_enabled': e.checks_enabled, 'notes': e.notes,
    }


def dependency_snapshot(d):
    d = Dependency.objects.get(pk=d.pk)
    return {'kind': d.kind, 'via': d.via, 'version': d.version, 'reference': d.reference, 'notes': d.notes}


def repository_snapshot(r):
    r = Repository.objects.get(pk=r.pk)
    hosting = RepositoryHosting.objects.filter(slug=r.hosting).first()
    return {'name': r.name, 'hosting': hosting.name if hosting else r.hosting, 'remote': r.remote_url,
            'local_path': r.local_path, 'private': r.private, 'notes': r.notes}


def _diff(before, after):
    if before is None:
        return [{'field': k, 'before': None, 'after': v} for k, v in after.items() if v not in ('', [], None)]
    return [{'field': k, 'before': before[k], 'after': v} for k, v in after.items() if before.get(k) != v]


def _record(action, target, project, label, before, after):
    fields = _diff(before, after)
    if not fields:
        return []
    user = _user()
    CatalogChange.objects.create(user=user, username=user.username, action=action, target=target,
                                 project=project, project_name=project.name, label=label, fields=fields)
    return fields


def _save(serializer):
    if not serializer.is_valid():
        raise ToolError(f'Nothing was saved: {names.errors_text(serializer.errors)}')
    return serializer.save()


def _ids(values, resolve):
    return [resolve(v).pk for v in values or ()]


def _apply(current, add, remove, resolve, what, owner):
    """`current` objects plus `add`, minus `remove` (all by name): the new list of ids."""
    ids = [o.pk for o in current]
    for value in remove or ():
        obj = resolve(value)
        if obj.pk not in ids:
            have = ', '.join(o.name for o in current) or 'none'
            raise ToolError(f'"{value}" isn’t one of {owner}’s {what} (they are: {have}). Nothing was saved.')
        ids.remove(obj.pk)
    for obj_id in _ids(add, resolve):
        if obj_id not in ids:
            ids.append(obj_id)
    return ids


def create_project(
    name: Annotated[str, Field(max_length=_max(Project, 'name'))],
    group: Annotated[str, Field(description='The group’s slug or name (get_catalog lists them).')],
    status: ProjectStatus = 'active',
    client: Annotated[str | None, Field(description='Its name; a new one is created.')] = None,
    description: Annotated[str | None, Field(description='One plain line, shown on the dashboard card.',
                                             max_length=_max(Project, 'description'))] = None,
    notes: Annotated[str | None, Field(description='Longer notes.')] = None,
    notes_markdown: Annotated[bool, Field(description='The notes are Markdown (else plain text).')] = True,
    technologies: Annotated[Names, Field(description='Names; new ones are created.')] = None,
    services: Annotated[Names, Field(description='Slugs or names of existing services.')] = None,
    repositories: Annotated[Names, Field(description=(
        'Names or slugs, or remote URLs or local paths: one not in the catalog yet is added.'))] = None,
) -> dict[str, Any]:
    """Add a project to the catalog. Add its environments afterwards with set_environment, and
    what it depends on with set_dependency."""
    with transaction.atomic():
        existing = [p for p in Project.objects.all() if p.name.casefold() == name.strip().casefold()]
        if existing:
            raise ToolError(f'A project named "{name}" exists already ({existing[0].slug}): use update_project.')
        payload = {
            'name': name.strip(), 'group': names.group(group), 'status': status,
            'description': description or '', 'notes': notes or '', 'notes_markdown': notes_markdown,
            'client': names.client(client).pk if client else None,
            'technologies': _ids(technologies, names.technology),
            'service_ids': _ids(services, names.service),
            'repository_ids': _ids(repositories, lambda v: names.repository(v, create=True)),
        }
        p = _save(ProjectSerializer(data=payload))
        fields = _record(CatalogChange.Action.CREATED, CatalogChange.Target.PROJECT, p, '', None,
                         project_snapshot(p))
    return {'result': 'created', 'project': f'{p.name} ({p.slug})', 'fields': fields}


def update_project(
    project: ProjectName,
    name: Annotated[str | None, Field(max_length=_max(Project, 'name'))] = None,
    slug: Annotated[str | None, Field(description=(
        'A new slug: the project page’s address, letters, digits and hyphens (kebab-case, like the '
        'name). Links to the old address stop working.'), max_length=_max(Project, 'slug'))] = None,
    group: Annotated[str | None, Field(description='The group’s slug or name.')] = None,
    status: ProjectStatus | None = None,
    client: Annotated[str | None, Field(description='Its name (a new one is created); "" for none.')] = None,
    description: Annotated[str | None, Field(description='One plain line; replaces the current one.',
                                             max_length=_max(Project, 'description'))] = None,
    notes: Annotated[str | None, Field(description='Replaces all the notes: read them first with get_project.')] = None,
    notes_markdown: bool | None = None,
    add_technologies: Annotated[Names, Field(description='Names; new ones are created.')] = None,
    remove_technologies: Names = None,
    add_services: Annotated[Names, Field(description='Slugs or names of existing services.')] = None,
    remove_services: Names = None,
    add_repositories: Annotated[Names, Field(description=(
        'Names or slugs, or remote URLs or local paths: one not in the catalog yet is added.'))] = None,
    remove_repositories: Names = None,
) -> dict[str, Any]:
    """Change a project's own fields (its slug too), and add or remove its technologies,
    services and repositories one by one. A repository's own fields (path, remote…) change with
    update_repository. Only what's passed changes; "" empties a text field."""
    p = names.project(project)
    with transaction.atomic():
        before = project_snapshot(p)
        payload = {}
        if name is not None:
            payload['name'] = name.strip()
        if slug is not None:
            if not slug.strip():
                raise ToolError('A project needs a slug: pass the new one.')
            payload['slug'] = slug.strip()
        if group is not None:
            payload['group'] = names.group(group)
        if status is not None:
            payload['status'] = status
        if client is not None:
            payload['client'] = names.client(client).pk if client.strip() else None
        for field, value in (('description', description), ('notes', notes), ('notes_markdown', notes_markdown)):
            if value is not None:
                payload[field] = value
        if add_technologies or remove_technologies:
            payload['technologies'] = _apply(p.technologies.all(), add_technologies, remove_technologies,
                                             names.technology, 'technologies', p.name)
        if add_services or remove_services:
            payload['service_ids'] = _apply(p.services.all(), add_services, remove_services,
                                            names.service, 'services', p.name)
        if add_repositories or remove_repositories:
            payload['repository_ids'] = _apply(
                p.repositories.all(), add_repositories, remove_repositories,
                lambda v: names.repository(v, create=v in (add_repositories or ())), 'repositories', p.name)
        if not payload:
            raise ToolError('Nothing to update: pass at least one field.')
        p = _save(ProjectSerializer(p, data=payload, partial=True))
        fields = _record(CatalogChange.Action.UPDATED, CatalogChange.Target.PROJECT, p, '', before,
                         project_snapshot(p))
    return {'result': 'updated' if fields else 'unchanged', 'project': f'{p.name} ({p.slug})', 'changed': fields}


def update_repository(
    project: ProjectName,
    repository: Annotated[str, Field(description=(
        'One of the project’s repositories: its name or slug, or its remote or local path '
        '(get_project lists them).'))],
    rename: Annotated[str | None, Field(description='A new name for it.', max_length=_max(Repository, 'name'))] = None,
    hosting: Annotated[str | None, Field(description=(
        'Where it’s hosted: a repository hosting’s slug or name (get_catalog lists them).'))] = None,
    remote: Annotated[str | None, Field(description='Its git remote URL; "" for none.',
                                        max_length=_max(Repository, 'remote_url'))] = None,
    local_path: Annotated[str | None, Field(description=(
        'The folder of your working copy, "" for none (the host scan matches the ones on its own '
        'machine). Where each environment runs from is set_environment’s path.'),
        max_length=_max(Repository, 'local_path'))] = None,
    private: bool | None = None,
    notes: Annotated[str | None, Field(description='Replaces its notes.')] = None,
) -> dict[str, Any]:
    """Change one of a project's repositories: its name, hosting, remote, local path, privacy
    or notes. A repository shared by several projects changes for all of them (the answer
    lists the others). For a GitHub repository the sync sets hosting and privacy, so those
    can't be changed here. Only what's passed changes; "" empties a text field."""
    p = names.project(project)
    repo = names.project_repository(p, repository)
    with transaction.atomic():
        before = repository_snapshot(repo)
        payload = {}
        if rename is not None:
            payload['name'] = rename.strip()
        if hosting is not None:
            payload['hosting'] = names.hosting(hosting)
        if private is not None:
            payload['private'] = private
        synced = [field for field in ('hosting', 'private') if field in payload and payload[field] != getattr(repo, field)]
        if repo.github_id and synced:
            raise ToolError(f'{repo.name} is synced from GitHub, which sets its {" and ".join(synced)}. Nothing was saved.')
        if remote is not None:
            payload['remote_url'] = remote.strip()
        if local_path is not None:
            path = local_path.strip()
            payload['local_path'] = path.rstrip('/') or path
        if notes is not None:
            payload['notes'] = notes
        if not payload:
            raise ToolError('Nothing to update: pass at least one field.')
        repo = _save(RepositorySerializer(repo, data=payload, partial=True))
        fields = _record(CatalogChange.Action.UPDATED, CatalogChange.Target.REPOSITORY, p, repo.name, before,
                         repository_snapshot(repo))
    result = {'result': 'updated' if fields else 'unchanged', 'project': f'{p.name} ({p.slug})',
              'repository': f'{repo.name} ({repo.slug})', 'changed': fields}
    others = [o.name for o in repo.projects.exclude(pk=p.pk)]
    if others:
        result['also_in'] = others
    return result


def _kind_from_name(name):
    folded = name.strip().casefold()
    for value, label in Environment.Kind.choices:
        if folded in (value, label.casefold()):
            return value
    return None


def set_environment(
    project: ProjectName,
    environment: Annotated[str, Field(description=(
        'The environment’s name (PROD, TEST, DEV, Local…): updated if the project has one by that '
        'name, created otherwise.'), max_length=_max(Environment, 'name'))],
    rename: Annotated[str | None, Field(description='A new name for it.', max_length=_max(Environment, 'name'))] = None,
    kind: EnvironmentKind | None = None,
    add_urls: Annotated[Names, Field(description='Its public http(s) URLs to add (each is health-checked).')] = None,
    remove_urls: Names = None,
    platform: Annotated[str | None, Field(description='The platform’s slug or name; "" for none.')] = None,
    runtime: Annotated[str | None, Field(description='Short: e.g. "Docker Compose", "gunicorn + systemd"; details go in notes.',
                                         max_length=_max(Environment, 'runtime'))] = None,
    path: Annotated[str | None, Field(description='Where it lives on the platform.',
                                      max_length=_max(Environment, 'path'))] = None,
    branch: Annotated[str | None, Field(description='The git branch it runs from (main, develop…); "" for none.',
                                        max_length=_max(Environment, 'branch'))] = None,
    deploy: Annotated[str | None, Field(description='How it’s deployed (a command, a script, a push…).',
                                        max_length=_max(Environment, 'deploy'))] = None,
    planned: Annotated[bool | None, Field(description=(
        'Not live yet: shown as planned and never health-checked. False once it goes live.'))] = None,
    checks_enabled: Annotated[bool | None, Field(description='Health checks: off for hosts the gateway can’t reach.')] = None,
    notes: Annotated[str | None, Field(description='Replaces its notes.')] = None,
) -> dict[str, Any]:
    """Create or update one environment of a project: where a copy of it runs. Only what's
    passed changes; "" empties a text field."""
    p = names.project(project)
    env = names.environment(p, environment, required=False)
    with transaction.atomic():
        before = environment_snapshot(env) if env else None
        payload = {}
        if env is None:
            kind = kind or _kind_from_name(environment)
            if not kind:
                raise ToolError(f'"{environment}" is a new environment: pass its kind '
                                f'({", ".join(Environment.Kind.values)}).')
            payload.update(project=p.pk, name=environment.strip())
        if kind is not None:
            payload['kind'] = kind
        if rename is not None:
            other = names.environment(p, rename, required=False)
            if other is not None and other != env:
                raise ToolError(f'{p.name} has an environment named "{rename}" already.')
            payload['name'] = rename.strip()
        if add_urls or remove_urls:
            urls = list(env.urls) if env else []
            norm = lambda u: u.strip().rstrip('/').casefold()
            for url in remove_urls or ():
                kept = [u for u in urls if norm(u) != norm(url)]
                if len(kept) == len(urls):
                    raise ToolError(f'"{url}" isn’t one of its URLs ({", ".join(urls) or "none"}). Nothing was saved.')
                urls = kept
            for url in add_urls or ():
                if all(norm(u) != norm(url) for u in urls):
                    urls.append(url.strip())
            payload['urls'] = urls
        if platform is not None:
            payload['platform'] = names.platform(platform).pk if platform.strip() else None
        for field, value in (('runtime', runtime), ('path', path), ('branch', branch), ('deploy', deploy),
                             ('planned', planned), ('checks_enabled', checks_enabled), ('notes', notes)):
            if value is not None:
                payload[field] = value
        if env is not None and not payload:
            raise ToolError('Nothing to update: pass at least one field.')
        env = _save(EnvironmentSerializer(env, data=payload, partial=env is not None))
        action = CatalogChange.Action.UPDATED if before else CatalogChange.Action.CREATED
        fields = _record(action, CatalogChange.Target.ENVIRONMENT, p, env.name, before, environment_snapshot(env))
    result = action if fields else 'unchanged'
    return {'result': result, 'project': f'{p.name} ({p.slug})', 'environment': env.name, 'changed': fields}


def set_dependency(
    project: Annotated[str, Field(description='The project that depends on the other (slug or name).')],
    depends_on: Annotated[str, Field(description='The project it depends on (slug or name).')],
    environment: Annotated[str | None, Field(description=(
        'Only for this environment of `project`, when it includes the other differently from the '
        'rest (e.g. DEV by symlink, PROD by git). Leave out for the whole project.'))] = None,
    kind: DependencyKind | None = None,
    via: Annotated[DependencyVia | None, Field(description=(
        'How it’s included, which decides how a change reaches it (get_catalog lists the meanings); "" for unknown.'))] = None,
    version: Annotated[str | None, Field(description='@main, v1.6, a commit… "" for none.',
                                         max_length=_max(Dependency, 'version'))] = None,
    reference: Annotated[str | None, Field(description='The URL, path or remote it’s included from.',
                                           max_length=_max(Dependency, 'reference'))] = None,
    notes: Annotated[str | None, Field(max_length=_max(Dependency, 'notes'))] = None,
) -> dict[str, Any]:
    """Create or update how one project depends on another: an app on its API or the auth
    server, a site on a UI library (by CDN, symlink, git clone…). Only what's passed changes."""
    p = names.project(project)
    target = names.project(depends_on)
    env = names.environment(p, environment) if environment else None
    existing = Dependency.objects.filter(project=p, depends_on=target, environment=env).first()
    label = f'→ {target.name}' + (f', {env.name}' if env else '')
    with transaction.atomic():
        before = dependency_snapshot(existing) if existing else None
        payload = {}
        if existing is None:
            payload.update(project=p.pk, depends_on=target.pk, environment=env.pk if env else None,
                           kind=kind or Dependency.Kind.OTHER)
        elif kind is not None:
            payload['kind'] = kind
        for field, value in (('via', via), ('version', version), ('reference', reference), ('notes', notes)):
            if value is not None:
                payload[field] = value
        if existing is not None and not payload:
            raise ToolError('Nothing to update: pass at least one field.')
        dep = _save(DependencySerializer(existing, data=payload, partial=existing is not None))
        action = CatalogChange.Action.UPDATED if before else CatalogChange.Action.CREATED
        fields = _record(action, CatalogChange.Target.DEPENDENCY, p, label, before, dependency_snapshot(dep))
    result = action if fields else 'unchanged'
    return {'result': result, 'dependency': f'{p.name} {label}', 'changed': fields}
