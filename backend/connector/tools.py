"""The connector's tools: five reads and eight writes over the catalog, the domains, the docs (of
projects and platforms), the backup jobs and the coding standards.

Plain synchronous functions on the ORM (server.py runs them in Django's thread). Every argument
names things by slug or name (names.py), and nothing a tool returns carries a database id:
Claude copies what it reads into its writes, and the user approves each write by reading its
arguments, so they must say "Rental shop", not "project 12".

Writes go through the same DRF serializers as the web forms, so they're validated the same way,
and each one is recorded as a CatalogChange with every changed field's value before and after.
Nothing is ever deleted here: technologies, services and repositories are added or removed one
by one (never replaced wholesale), so a session that knows only part of a project can't wipe
the rest.

Backup jobs are proposed, not decided: one created here waits for the user's approval in the
web app before its agent is even told about it, and an approved one changes only there (here:
its notes, and "back up now"), so no session can quietly weaken a backup that runs.
"""
import contextvars
from collections import defaultdict
from datetime import date
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent
from pydantic import Field
from rest_framework import serializers

from backups import planning
from backups.models import BackupAgent, BackupJob, BackupTarget
from backups.serializers import DEFAULT_EXCLUDES, BackupJobSerializer
from catalog.models import (CatalogChange, Client, Dependency, Environment, Platform, PlatformKind, Project,
                            ProjectGroup, Repository, RepositoryHosting, Service, Technology, TechnologyCategory)
from catalog.serializers import (DependencySerializer, EnvironmentSerializer, ProjectSerializer,
                                 RepositorySerializer)
from domains import registry
from domains.models import Domain
from domains.serializers import DomainSerializer
from monitoring import attention
from projectdocs.models import MAX_BODY, Doc
from projectdocs.serializers import DocSerializer
from monitoring.models import UrlCheck
from standards import text as standards_text
from standards.models import ProjectFacts, sections_for
from . import names

RECENT_CHANGES = 5

# The user the current call acts for (server.py sets it around each call).
current_user = contextvars.ContextVar('connector_user', default=None)

ProjectStatus = Literal[tuple(Project.Status.values)]
RepositoryStatus = Literal[tuple(Repository.Status.values)]
EnvironmentKind = Literal[tuple(Environment.Kind.values)]
DependencyKind = Literal[tuple(Dependency.Kind.values)]
DependencyVia = Literal[tuple(Dependency.Via.values) + ('',)]
BackupKind = Literal[tuple(BackupJob.Kind.values)]
BackupFrequency = Literal[tuple(BackupJob.Frequency.values)]

ProjectName = Annotated[str, Field(description='The project’s slug or name (get_catalog lists them).')]
DocProject = Annotated[str | None, Field(description=(
    'For a project’s doc: the project’s slug or name. Name a project or a platform, not both.'))]
DocPlatform = Annotated[str | None, Field(description=(
    'For a platform’s doc (how a server is set up, what its cron runs, how to restore it): the '
    'platform’s slug or name.'))]
Names = list[str] | None


def _max(model, field):
    """A text field's length limit, for the tools' schemas: a longer value is refused before
    the call, by its argument, and Claude sees the limit up front."""
    return model._meta.get_field(field).max_length


# Reads

def get_catalog() -> dict[str, Any]:
    """The catalog's vocabulary and every project on one line: the groups, platforms, clients,
    technologies (by category) and services that writes can name, the allowed values of the
    fixed fields, the platforms' docs (get_project_doc reads one), the backup targets of each
    platform with a backup agent (the only ones set_backup_job can use), then each project with
    its group, status, client and environments. Read it first to know the exact names."""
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
        'platforms': [_platform_line(p, kinds) for p in Platform.objects.prefetch_related('docs')],
        'repository_hostings': [f'{h.name} ({h.slug})' for h in RepositoryHosting.objects.all()],
        'repository_statuses': Repository.Status.values,
        'clients': [c.name for c in Client.objects.all()],
        'technologies': dict(sorted(technologies.items())),
        'services': [f'{s.name} ({s.slug})' + (f': {s.kind}' if s.kind else '') for s in Service.objects.all()],
        'backup_targets': _backup_targets(),
        'projects': [_project_line(p, group_names) for p in projects],
    }


def _platform_line(p, kinds):
    line = f'{p.name} ({p.slug}): {kinds.get(p.kind, p.kind)}'
    docs = [f'{d.title} ({d.slug})' for d in p.docs.all()]
    return line + (f' · docs: {", ".join(docs)}' if docs else '')


def _doc_line(d):
    return f'{d.title} ({d.slug}), updated {timezone.localtime(d.updated_at):%Y-%m-%d}'


UPLOADS_KEY = 'Stored by the gateway: uploads, encrypted, from any platform with an agent'


def _backup_targets():
    """{platform: [target line]} for the platforms whose agent runs backup jobs, and the
    targets the gateway stores (any of those platforms' jobs can upload there)."""
    with_agent = set(BackupAgent.objects.values_list('platform_id', flat=True))
    out = defaultdict(list)
    for t in BackupTarget.objects.select_related('platform'):
        if t.stored_by == BackupTarget.StoredBy.GATEWAY:
            out[UPLOADS_KEY].append(f'{t.name}: {t.get_location_display()}' + (
                f' · keeps {t.keep_days} days, at least the newest {t.keep}' if t.keep_days else ''))
        elif t.platform_id in with_agent:
            keeps = f' · keeps the newest {t.keep}' if t.keep else ''
            out[f'{t.platform.name} ({t.platform.slug})'].append(
                f'{t.name}: {t.path} · {t.get_location_display()}{keeps}')
    return dict(out)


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


def _project_hosts(p):
    return {_host(url) for e in p.environments.all() for url in e.urls} - {''}


def _project_domains(p):
    """The domains a project uses: those its URLs fall under, and those linked to it."""
    hosts = _project_hosts(p)
    linked = set(p.domains.values_list('pk', flat=True))
    return [d for d in Domain.objects.select_related('registrar_service', 'dns_service', 'client')
            if d.pk in linked or any(d.covers(h) for h in hosts)]


def _domain_service(service, registry_text):
    """Where a domain is renewed or its DNS edited: the linked service, or else what the
    registry says, marked as such (so a missing link shows)."""
    if service:
        return service.name
    return f'{registry_text} (per the registry; no service linked)' if registry_text else None


def _inside(path, folder):
    path, folder = path.rstrip('/'), folder.rstrip('/')
    return bool(folder) and (path == folder or path.startswith(folder + '/'))


def get_project(project: ProjectName) -> dict[str, Any]:
    """Everything about one project: its environments (URLs, platform, path, runtime, deploy,
    and each URL's live status), repositories, technologies, what it depends on and how it
    includes it (via, version, reference), what depends on it, services, links, domains, its
    docs and those of the platforms it runs on (get_project_doc reads one), its backup jobs (what, when, where to, whether approved,
    the last run), what needs attention,
    its latest changes, the titles of the coding standards for it (get_standards has their
    text), and the place in jpm it's linked to, by its path (the JPM connector reads its tasks)."""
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
    domains = _project_domains(p)
    group = ProjectGroup.objects.filter(slug=p.group).first()
    hostings = dict(RepositoryHosting.objects.values_list('slug', 'name'))
    platforms = {e.platform_id for e in p.environments.all() if e.platform_id}
    platform_docs = defaultdict(list)
    for d in Doc.objects.filter(platform__in=platforms).select_related('platform').order_by('platform__name', 'position', 'title'):
        platform_docs[f'{d.platform.name} ({d.platform.slug})'].append(_doc_line(d))
    return _compact({
        'name': p.name,
        'slug': p.slug,
        'group': group.name if group else p.group,
        'status': p.status,
        'client': p.client.name if p.client else None,
        'description': p.description,
        'notes': p.notes,
        'notes_format': 'markdown' if p.notes_markdown else 'plain',
        # The place in jpm it's linked to, by its path: the JPM connector's tools read its tasks.
        'jpm': f'{p.get_jpm_kind_display().lower()} "{p.jpm_label}"' if p.jpm_kind else None,
        'technologies': sorted(t.name for t in p.technologies.all()),
        'environments': [_compact({
            'name': e.name, 'kind': e.kind, 'planned': e.planned, 'urls': e.urls,
            'platform': e.platform.name if e.platform else None,
            'runtime': e.runtime, 'path': e.path, 'branch': e.branch, 'deploy': e.deploy,
            'health_checks': 'off (planned)' if e.planned else 'on' if e.checks_enabled else 'off',
            'notes': e.notes,
            'live': live.get(e.pk),
        }) for e in p.environments.all()],
        'repositories': [_compact({
            'name': r.name, 'slug': r.slug, 'status': r.status, 'hosting': hostings.get(r.hosting, r.hosting),
            'remote': r.remote_url, 'local_path': r.local_path, 'github': r.github_url, 'private': r.private,
            'notes': r.notes,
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
        'domains': [_compact({
            'name': d.name, 'expires': d.expires_on.isoformat() if d.expires_on else None,
            'auto_renew': d.auto_renew, 'registrar': _domain_service(d.registrar_service, d.registrar),
            'dns': _domain_service(d.dns_service, d.dns_provider),
            'client': d.client.name if d.client else None, 'notes': d.notes,
        }) for d in domains],
        'docs': [_doc_line(d) for d in p.docs.all()],
        'platform_docs': dict(platform_docs),
        'backups': [_backup_job(j) for j in p.backup_jobs.select_related('platform', 'environment')],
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


def _doc_owner(project, platform):
    """The project or the platform a doc tool is about, and what to call it in the answer."""
    if bool(project) == bool(platform):
        raise ToolError('Name a project or a platform: the doc belongs to one of them.')
    if project:
        p = names.project(project)
        return p, 'project'
    return names.platform(platform), 'platform'


def get_project_doc(
    doc: Annotated[str, Field(description='The doc’s title or slug (get_project and get_catalog list them).')],
    project: DocProject = None,
    platform: DocPlatform = None,
) -> TextContent:
    """One doc, in Markdown: a project's runbook, architecture, decisions…, or a platform's
    setup, scheduled jobs, restore steps: whatever the user keeps there, longer than the notes."""
    owner, kind = _doc_owner(project, platform)
    d = names.doc(owner, doc)
    head = f'_“{d.title}”, a doc of the {kind} {owner.name} ({owner.slug}). Updated {timezone.localtime(d.updated_at):%Y-%m-%d}._'
    return _markdown(f'{head}\n\n{d.body}' if d.body else f'{head}\n\n(empty)')


def _markdown(text):
    return TextContent(type='text', text=text)


def change_line(change):
    who = change.username or 'someone'
    what = change.target + (f' {change.label}' if change.label else '')
    fields = ', '.join(f['field'] for f in change.fields)
    return f'{_when(change.at)} {who} {change.action} {what}' + (f': {fields}' if fields else '')


def _schedule(job):
    if not job.enabled:
        return 'not scheduled (runs only when asked)'
    label = job.get_frequency_display()                 # "Every week (Sunday)"
    return f'{label[0].lower()}{label[1:]} at {job.hour:02d}:00'


def _size(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024


def _backup_job(job):
    last = planning.latest_run(job)
    problem = planning.job_problem(job, last=last)
    return _compact({
        'job': f'{job.name} ({job.slug})',
        'approved': job.approved,                   # always there: a missing key isn't "approved"
        'kind': job.kind, 'source': job.source, 'credentials': job.credentials,
        'environment': job.environment.name if job.environment else None,
        'platform': job.platform.name,
        'targets': [t.name for t in job.ordered_targets()],
        'schedule': _schedule(job),
        'excludes': job.excludes, 'folder': job.folder, 'prefix': job.prefix, 'notes': job.notes,
        'last_run': (f'{last.get_status_display()}, {_when(last.started_at)}'
                     + (f', {_size(last.size)}' if last.size is not None else '')) if last else 'never',
        'problem': problem[1] if problem else None,
    })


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
    return {'name': r.name, 'status': r.status, 'hosting': hosting.name if hosting else r.hosting,
            'remote': r.remote_url, 'local_path': r.local_path, 'private': r.private, 'notes': r.notes}


def domain_snapshot(d):
    d = Domain.objects.select_related('registrar_service', 'dns_service', 'client').get(pk=d.pk)
    return {
        'name': d.name, 'registrar': d.registrar_service.name if d.registrar_service else '',
        'dns': d.dns_service.name if d.dns_service else '', 'client': d.client.name if d.client else '',
        'auto_renew': d.auto_renew, 'expires_on': d.expires_on.isoformat() if d.expires_on else '',
        'projects': sorted(p.name for p in d.projects.all()), 'notes': d.notes,
    }


def doc_snapshot(d):
    d = Doc.objects.get(pk=d.pk)
    return {'title': d.title, 'body': d.body}


def backup_job_snapshot(j):
    j = BackupJob.objects.select_related('platform', 'environment').get(pk=j.pk)
    return {
        'name': j.name, 'kind': j.kind, 'source': j.source, 'credentials': j.credentials,
        'platform': j.platform.name, 'environment': j.environment.name if j.environment else '',
        'targets': [t.name for t in j.ordered_targets()], 'frequency': j.frequency, 'hour': j.hour,
        'excludes': list(j.excludes), 'folder': j.folder, 'prefix': j.prefix, 'notes': j.notes,
        'approved': j.approved,
    }


def _diff(before, after):
    if before is None:
        return [{'field': k, 'before': None, 'after': v} for k, v in after.items() if v not in ('', [], None)]
    return [{'field': k, 'before': before[k], 'after': v} for k, v in after.items() if before.get(k) != v]


def _record(action, target, project, label, before, after, platform=None):
    """One CatalogChange, filed under the project, or under the platform for a platform's doc."""
    fields = _diff(before, after)
    if not fields:
        return []
    user = _user()
    CatalogChange.objects.create(user=user, username=user.username, action=action, target=target,
                                 project=project, platform=platform, project_name=(project or platform).name,
                                 label=label, fields=fields)
    return fields


def _save(serializer, **extra):
    if not serializer.is_valid():
        raise ToolError(f'Nothing was saved: {names.errors_text(serializer.errors)}')
    return serializer.save(**extra)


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
    status: Annotated[RepositoryStatus | None, Field(description=(
        'Discontinued and archived ones are off the Repositories page unless asked for, and never need '
        'attention. The GitHub sync sets archived, or back to active, when GitHub’s archive flag changes.'))] = None,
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
    """Change one of a project's repositories: its name, status, hosting, remote, local path,
    privacy or notes. A repository shared by several projects changes for all of them (the answer
    lists the others). For a GitHub repository the sync sets hosting and privacy, so those
    can't be changed here. Only what's passed changes; "" empties a text field."""
    p = names.project(project)
    repo = names.project_repository(p, repository)
    with transaction.atomic():
        before = repository_snapshot(repo)
        payload = {}
        if rename is not None:
            payload['name'] = rename.strip()
        if status is not None:
            payload['status'] = status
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


def set_domain(
    project: ProjectName,
    domain: Annotated[str, Field(description=(
        'The registered name, like example.com: changed if the gateway tracks it, tracked otherwise. Only '
        'domains the user owns or renews for a client are tracked.'), max_length=_max(Domain, 'name'))],
    registrar: Annotated[str | None, Field(description=(
        'The service it’s renewed at, by name or slug (get_catalog lists the services); "" for none.'))] = None,
    dns: Annotated[str | None, Field(description=(
        'The service its DNS zone is edited at, by name or slug; "" for none.'))] = None,
    client: Annotated[str | None, Field(description=(
        'Whose it is, when the user renews it for a client (a new client is created); "" for the user’s own.'))] = None,
    auto_renew: bool | None = None,
    expires_on: Annotated[date | None, Field(description=(
        'Only for endings whose registry publishes no expiry (.eu, .es): the date it expires. Elsewhere the '
        'registry’s date wins.'))] = None,
    notes: Annotated[str | None, Field(description='Replaces its notes.')] = None,
) -> dict[str, Any]:
    """Set how one of a project's domains is renewed and run: the service it's renewed at, the
    one its DNS zone is edited at, whose it is, auto-renew and notes. A domain the project's URLs
    don't fall under is linked to the project (a redirect, a parked name); one the gateway doesn't
    track yet is tracked, and the registry is asked about it within minutes. The registry's own
    data (expiry, registrar, nameservers) comes from those lookups. Only what's passed changes."""
    p = names.project(project)
    try:
        name = DomainSerializer().validate_name(domain)
    except serializers.ValidationError:
        raise ToolError(f'"{domain}" isn’t a domain name, like example.com.')
    if registry.registered_name(name) != name:
        raise ToolError(f'{name} is a host: pass the registered name, {registry.registered_name(name)}.')
    existing = Domain.objects.filter(name=name).first()
    with transaction.atomic():
        before = domain_snapshot(existing) if existing else None
        payload = {} if existing else {'name': name}
        if registrar is not None:
            payload['registrar_service'] = names.service(registrar).pk if registrar.strip() else None
        if dns is not None:
            payload['dns_service'] = names.service(dns).pk if dns.strip() else None
        if client is not None:
            payload['client'] = names.client(client).pk if client.strip() else None
        if auto_renew is not None:
            payload['auto_renew'] = auto_renew
        if expires_on is not None:
            payload['expires_on'] = expires_on.isoformat()
        if notes is not None:
            payload['notes'] = notes
        if existing and not payload:
            raise ToolError('Nothing to update: pass at least one field.')
        linked = existing is not None and existing.projects.filter(pk=p.pk).exists()
        if not linked and not any(Domain(name=name).covers(h) for h in _project_hosts(p)):
            payload['projects'] = [*(existing.projects.values_list('pk', flat=True) if existing else []), p.pk]
        d = _save(DomainSerializer(existing, data=payload, partial=existing is not None))
        action = CatalogChange.Action.UPDATED if before else CatalogChange.Action.CREATED
        fields = _record(action, CatalogChange.Target.DOMAIN, p, d.name, before, domain_snapshot(d))
    result = {'result': action if fields else 'unchanged', 'project': f'{p.name} ({p.slug})',
              'domain': d.name, 'changed': fields}
    if before is None:
        result['note'] = 'Tracked: the registry is asked within minutes (expiry, registrar, nameservers).'
    others = [o.name for o in d.projects.exclude(pk=p.pk)]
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


def _default_targets(platform):
    """A new job's targets when none are named: all the platform's own, the same machine first;
    for a platform with none (its backups leave it), the targets the gateway stores."""
    order = {BackupTarget.Location.SAME_MACHINE: 0, BackupTarget.Location.HOME: 1, BackupTarget.Location.OFFSITE: 2}
    rows = list(platform.backup_targets.filter(stored_by=BackupTarget.StoredBy.AGENT)) or \
        list(BackupTarget.objects.filter(stored_by=BackupTarget.StoredBy.GATEWAY))
    if not rows:
        raise ToolError(f'{platform.name} has no backup target yet: the user adds one on the Backups page.')
    return [t.pk for t in sorted(rows, key=lambda t: (order.get(t.location, 9), t.name))]


def set_backup_job(
    project: ProjectName,
    job: Annotated[str, Field(description=(
        'The job’s name or slug: updated if the project has a backup job by that name, created otherwise.'),
        max_length=_max(BackupJob, 'name'))],
    kind: Annotated[BackupKind | None, Field(description=(
        'mysql: a MySQL dump; files: a folder, zipped; sqlite: a SQLite database file (through its backup '
        'API, safe while the app writes); newest: the newest file of a kind in a folder, as it is (a dump a '
        'cron job makes there). Needed for a new job.'))] = None,
    source: Annotated[str | None, Field(description=(
        'mysql: the database name. files and sqlite: the absolute path. newest: the folder and which of its '
        'files count, e.g. /backup/shop/*.sql.gz (a dump folder also holds the script’s log). Paths must be '
        'inside the folders the agent may read (its own config on the server says which: outside them, the '
        'run fails). Needed for a new job.'), max_length=_max(BackupJob, 'source'))] = None,
    credentials: Annotated[str | None, Field(description=(
        'mysql only: the name of the option file holding the database login, in the agent’s credentials '
        'folder (e.g. shop.cnf). Never the password itself: the user writes that file.'),
        max_length=_max(BackupJob, 'credentials'))] = None,
    platform: Annotated[str | None, Field(description=(
        'Where the job runs: a platform with a backup agent (get_catalog lists them, with their targets). '
        'Needed for a new job.'))] = None,
    environment: Annotated[str | None, Field(description=(
        'The project’s environment it backs up (PROD…); "" for none.'))] = None,
    targets: Annotated[Names, Field(description=(
        'Targets by name, in order: the job’s platform’s own (the backup is made in the first, then copied '
        'to the others) and those the gateway stores (uploaded, encrypted). Without them, a new job uses all '
        'the platform’s own targets, the same machine first, or the gateway’s if it has none.'))] = None,
    frequency: BackupFrequency | None = None,
    hour: Annotated[int | None, Field(ge=0, le=23, description='The hour it runs at, local time (0-23).')] = None,
    excludes: Annotated[Names, Field(description=(
        'files only: zip patterns to leave out (e.g. */cache/*), replacing the default (node_modules '
        'and virtualenvs).'))] = None,
    folder: Annotated[str | None, Field(description='Where in each target; default: the job’s slug.',
                                        max_length=_max(BackupJob, 'folder'))] = None,
    prefix: Annotated[str | None, Field(description='The start of each file’s name; default: the job’s slug.',
                                        max_length=_max(BackupJob, 'prefix'))] = None,
    notes: Annotated[str | None, Field(description='Replaces its notes.')] = None,
    run_now: Annotated[bool, Field(description=(
        'Back it up at the agent’s next check-in (every 15 minutes) instead of at its scheduled time, to '
        'try it. A new job is backed up as soon as the user approves it.'))] = False,
) -> dict[str, Any]:
    """Propose a backup job for a project, or change one you proposed. A new job waits for the
    user's approval on the web app's Backups page, and nothing runs it until then. Once it's
    approved, only its notes change here (and run_now): anything else, the user changes in the
    web app. Only what's passed changes."""
    p = names.project(project)
    existing = names.backup_job(p, job, required=False)
    if existing is not None and existing.approved:
        locked = [name for name, value in (
            ('kind', kind), ('source', source), ('credentials', credentials), ('platform', platform),
            ('environment', environment), ('targets', targets), ('frequency', frequency), ('hour', hour),
            ('excludes', excludes), ('folder', folder), ('prefix', prefix)) if value is not None]
        if locked:
            raise ToolError(f'"{existing.name}" is approved, so only its notes change here (and run_now): ask '
                            f'the user to change {", ".join(locked)} on the Backups page. Nothing was saved.')
    plat = names.platform(platform) if platform is not None else (existing.platform if existing else None)
    if existing is None and (kind is None or source is None or plat is None):
        raise ToolError(f'"{job}" is a new backup job: pass its kind, source and platform.')
    moved = plat is not None and (existing is None or plat != existing.platform)
    if moved and not BackupAgent.objects.filter(platform=plat).exists():
        raise ToolError(f'{plat.name} has no backup agent, so nothing would run a job there. '
                        'get_catalog lists the platforms that have one.')
    new_kind = kind or existing.kind
    if excludes is not None and new_kind != BackupJob.Kind.FILES:
        raise ToolError('excludes is for files jobs only.')
    if credentials is not None and new_kind != BackupJob.Kind.MYSQL:
        raise ToolError('credentials is for mysql jobs only.')

    with transaction.atomic():
        before = backup_job_snapshot(existing) if existing else None
        payload = {}
        if existing is None:
            payload.update(name=job.strip(), project=p.pk)
        if moved:
            payload['platform'] = plat.pk
            if targets is None:
                payload['target_ids'] = _default_targets(plat)
        if targets is not None:
            payload['target_ids'] = [t.pk for t in names.backup_targets(plat, targets)]
        if environment is not None:
            payload['environment'] = names.environment(p, environment).pk if environment.strip() else None
        if existing is not None and kind is not None and kind != existing.kind:
            # What only the old kind used goes, as the web form does.
            if kind != BackupJob.Kind.FILES and excludes is None:
                payload['excludes'] = []
            if kind == BackupJob.Kind.FILES and excludes is None:
                payload['excludes'] = DEFAULT_EXCLUDES
            if kind != BackupJob.Kind.MYSQL and credentials is None:
                payload['credentials'] = ''
        for field, value in (('kind', kind), ('source', source), ('credentials', credentials),
                             ('frequency', frequency), ('hour', hour), ('excludes', excludes),
                             ('folder', folder), ('prefix', prefix), ('notes', notes)):
            if value is not None:
                payload[field] = value
        if existing is not None and not payload and not run_now:
            raise ToolError('Nothing to update: pass at least one field, or run_now.')
        if existing is None:
            saved = _save(BackupJobSerializer(data=payload), approved=False)
        elif payload:
            saved = _save(BackupJobSerializer(existing, data=payload, partial=True))
        else:
            saved = existing
        if run_now:
            saved.requested_at = timezone.now()
            saved.save(update_fields=['requested_at'])
        action = CatalogChange.Action.UPDATED if before else CatalogChange.Action.CREATED
        fields = _record(action, CatalogChange.Target.BACKUP_JOB, p, saved.name, before, backup_job_snapshot(saved))

    steps = []
    if not saved.approved:
        steps.append('It waits for the user’s approval on the web app’s Backups page: nothing runs it before.'
                     + (' It’s backed up as soon as it’s approved.' if saved.requested_at else ''))
    elif run_now:
        steps.append('The agent backs it up at its next check-in, within 15 minutes: get_project then shows the run.')
    if saved.kind == BackupJob.Kind.MYSQL and (existing is None or credentials is not None):
        steps.append(f'The agent reads the database login from {saved.credentials} in its credentials folder. '
                     'If that file doesn’t exist yet, the user creates it (mode 600): give them its lines with '
                     'a placeholder for the password, which never goes through here.')
    result = action if fields else ('backup requested' if run_now else 'unchanged')
    return {'result': result, 'project': f'{p.name} ({p.slug})', 'job': f'{saved.name} ({saved.slug})',
            'approved': saved.approved, 'changed': fields, **({'next': ' '.join(steps)} if steps else {})}


def set_project_doc(
    doc: Annotated[str, Field(description=(
        'The doc’s title or slug: replaced if the project or platform has a doc by that name, created '
        'with this title otherwise.'), max_length=_max(Doc, 'title'))],
    body: Annotated[str, Field(description=(
        'Its whole text, in Markdown: it replaces the current one, so read it first with '
        'get_project_doc and change only what you mean to. Never secrets: say where they live.'),
        max_length=MAX_BODY)],
    project: DocProject = None,
    platform: DocPlatform = None,
    rename: Annotated[str | None, Field(description='A new title for it.',
                                        max_length=_max(Doc, 'title'))] = None,
) -> dict[str, Any]:
    """Create a project's or a platform's doc, or replace its text: the place for documentation
    longer than the notes (a project's runbook, architecture, decisions…; a platform's setup,
    scheduled jobs, restore steps). Keep it in step with the code or the server. The change log
    keeps the text before and after; docs are deleted only in the web app."""
    owner, kind = _doc_owner(project, platform)
    existing = names.doc(owner, doc, required=False)
    with transaction.atomic():
        before = doc_snapshot(existing) if existing else None
        payload = {'body': body}
        if existing is None:
            payload.update({kind: owner.pk, 'title': (rename or doc).strip()})
        elif rename is not None:
            payload['title'] = rename
        saved = _save(DocSerializer(existing, data=payload, partial=existing is not None))
        action = CatalogChange.Action.UPDATED if before else CatalogChange.Action.CREATED
        fields = _record(action, CatalogChange.Target.DOC, owner if kind == 'project' else None, saved.title,
                         before, doc_snapshot(saved), platform=owner if kind == 'platform' else None)
    result = action if fields else 'unchanged'
    return {'result': result, kind: f'{owner.name} ({owner.slug})', 'doc': f'{saved.title} ({saved.slug})',
            'changed': [{**f, 'before': _gist(f['before']), 'after': _gist(f['after'])} for f in fields]}


def _gist(value, limit=300):
    """A long text cut short for the tool's answer: the change log keeps all of it."""
    if isinstance(value, str) and len(value) > limit:
        return f'{value[:limit]}… ({len(value)} characters)'
    return value
