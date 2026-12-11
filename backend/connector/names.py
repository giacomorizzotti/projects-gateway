"""Names in, names out: what a tool argument names, found in the catalog.

Every argument that points at something takes its slug or its name (case doesn't matter). A
name shared by two rows is refused, with the candidates and their slugs; an unknown one is
refused with the closest names, so Claude can correct itself. Nothing is written before every
name in a call has been resolved.

Technologies and clients that don't exist yet are created on the spot, as the web forms do;
repositories too, when given by a remote URL or a local path. Platforms, groups, services and
repository hostings must exist: they're created in the web app.
"""
from django.db.models import Q
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework import serializers as drf

from backups.models import BackupJob, BackupTarget
from catalog.github import parse_remote
from catalog.models import (Client, Platform, Project, ProjectGroup, Repository, RepositoryHosting, Service,
                            Technology)
from catalog.serializers import ClientSerializer, RepositorySerializer, TechnologySerializer
from standards.models import Standard

MAX_SUGGESTIONS = 6


def _fold(text):
    return (text or '').strip().casefold()


def _describe(row):
    slug = getattr(row, 'slug', None)
    return f'"{row.name}" ({slug})' if slug and slug != row.name else f'"{row.name}"'


def pick(rows, value, what, listed_by='get_catalog'):
    """The one row whose slug, or else whose name, is `value`."""
    rows = list(rows)
    text = _fold(value)
    if not text:
        raise ToolError(f'Name the {what}.')
    for row in rows:
        if getattr(row, 'slug', None) and row.slug.casefold() == text:
            return row
    matches = [row for row in rows if _fold(row.name) == text]
    if len(matches) == 1:
        return matches[0]
    if matches:
        options = '; '.join(_describe(row) for row in matches)
        raise ToolError(f'More than one {what} is named "{value}": {options}. Pass its slug instead.')
    close = _close(rows, text)
    hint = (f' Did you mean {"; ".join(_describe(r) for r in close[:MAX_SUGGESTIONS])}?' if close
            else f' {listed_by} lists them.')
    raise ToolError(f'No {what} is named "{value}".{hint}')


def _words(text):
    return {w for w in text.replace('-', ' ').replace('_', ' ').split() if len(w) >= 3}


def _close(rows, text):
    """Rows whose name or slug contains `text`, else those sharing a word with it, most first."""
    within = [row for row in rows if text in _fold(row.name) or text in _fold(getattr(row, 'slug', ''))]
    if within:
        return within
    words = _words(text)
    scored = [(len(words & (_words(_fold(row.name)) | _words(_fold(getattr(row, 'slug', ''))))), row)
              for row in rows]
    return [row for score, row in sorted(scored, key=lambda pair: -pair[0]) if score]


def project(value):
    return pick(Project.objects.all(), value, 'project')


def group(value):
    return pick(ProjectGroup.objects.all(), value, 'group').slug


def platform(value):
    return pick(Platform.objects.all(), value, 'platform')


def service(value):
    return pick(Service.objects.all(), value, 'service')


def environment(project_obj, value, required=True):
    """The project's environment with that name, or None (when not `required`)."""
    text = _fold(value)
    matches = [e for e in project_obj.environments.all() if _fold(e.name) == text]
    if len(matches) > 1:
        raise ToolError(f'{project_obj.name} has more than one environment named "{value}": rename one in the web app.')
    if matches:
        return matches[0]
    if required:
        names = ', '.join(f'"{e.name}"' for e in project_obj.environments.all()) or 'none'
        raise ToolError(f'{project_obj.name} has no environment named "{value}". Its environments: {names}.')
    return None


def backup_job(project_obj, value, required=True):
    """The project's backup job with that name or slug, or None (when not `required`). A job of
    another project, or of none, is refused: it's changed in the web app."""
    text = _fold(value)
    rows = list(project_obj.backup_jobs.all())
    found = next((row for row in rows if row.slug.casefold() == text), None)
    if found:
        return found
    matches = [row for row in rows if _fold(row.name) == text]
    if len(matches) > 1:
        raise ToolError(f'{project_obj.name} has more than one backup job named "{value}": pass its slug.')
    if matches:
        return matches[0]
    other = BackupJob.objects.select_related('project').filter(slug__iexact=text).first()
    if other is not None:
        owner = other.project.name if other.project else 'no project'
        raise ToolError(f'The backup job "{other.slug}" belongs to {owner}: change it in the web app.')
    if required:
        have = ', '.join(_describe(row) for row in rows) or 'none'
        raise ToolError(f'{project_obj.name} has no backup job named "{value}". Its jobs: {have}.')
    return None


def project_doc(project_obj, value, required=True):
    """The project's doc with that slug or title, or None (when not `required`)."""
    rows = list(project_obj.docs.all())
    text = _fold(value)
    found = next((row for row in rows if row.slug.casefold() == text or _fold(row.title) == text), None)
    if found or not required:
        return found
    have = ', '.join(_describe(row) for row in rows) or 'none'
    raise ToolError(f'{project_obj.name} has no doc named "{value}". Its docs: {have}.')


def backup_targets(platform_obj, values):
    """Backup targets by name, in that order: the platform's own, or those the gateway stores."""
    rows = list(BackupTarget.objects.filter(Q(platform=platform_obj, stored_by=BackupTarget.StoredBy.AGENT)
                                            | Q(stored_by=BackupTarget.StoredBy.GATEWAY)))
    return [pick(rows, value, f'backup target for {platform_obj.name}') for value in values]


def client(value):
    """The client, created if it's new (as the project form does)."""
    text = _fold(value)
    for row in Client.objects.all():
        if text in (row.slug.casefold(), _fold(row.name)):
            return row
    serializer = ClientSerializer(data={'name': value.strip()})
    _check(serializer, 'client')
    return serializer.save()


def standard(value):
    return pick(Standard.objects.all(), value, 'section of the standards', listed_by='get_standards')


def existing_technology(value):
    """The technology by that name, or None: reading never creates one."""
    text = _fold(value)
    return next((row for row in Technology.objects.all() if _fold(row.name) == text), None)


def technology(value):
    """The technology, created in "other" if it's new (as the project form does)."""
    text = _fold(value)
    for row in Technology.objects.all():
        if _fold(row.name) == text:
            return row
    serializer = TechnologySerializer(data={'name': value.strip()})
    _check(serializer, 'technology')
    return serializer.save()


def looks_like_location(value):
    """A remote URL or a local path, rather than a repository's name."""
    text = (value or '').strip()
    return text.startswith(('/', '~')) or '://' in text or (':' in text and '@' in text)


def _same_remote(a, b):
    ka, kb = parse_remote(a), parse_remote(b)
    if ka or kb:
        return ka == kb
    norm = lambda u: (u or '').strip().lower().removesuffix('/').removesuffix('.git')
    return bool(norm(a)) and norm(a) == norm(b)


def _is_at(row, text, is_path):
    if is_path:
        return bool(row.local_path) and row.local_path.rstrip('/') == text.rstrip('/')
    return bool(row.remote_url) and _same_remote(row.remote_url, text)


def repository(value, create=False):
    """A repository by name or slug, or by its remote URL or local path. One given by a remote
    or path that isn't in the catalog is created (with `create`): a GitHub one fills in at the
    next sync."""
    text = (value or '').strip()
    if not looks_like_location(text):
        return pick(Repository.objects.all(), text, 'repository')
    is_path = text.startswith(('/', '~'))
    for row in Repository.objects.all():
        if _is_at(row, text, is_path):
            return row
    if not create:
        raise ToolError(f'No repository in the catalog has {"the path" if is_path else "the remote"} "{text}".')
    serializer = RepositorySerializer(data=_new_repository(text, is_path))
    _check(serializer, 'repository')
    return serializer.save()


def project_repository(project_obj, value):
    """One of the project's repositories, by name or slug, or by its remote URL or local path."""
    rows = list(project_obj.repositories.all())
    text = (value or '').strip()
    if not looks_like_location(text):
        return pick(rows, text, f'repository of {project_obj.name}', listed_by='get_project')
    is_path = text.startswith(('/', '~'))
    for row in rows:
        if _is_at(row, text, is_path):
            return row
    have = ', '.join(_describe(row) for row in rows) or 'none'
    raise ToolError(f'None of {project_obj.name}’s repositories has {"the path" if is_path else "the remote"} '
                    f'"{text}" (they are: {have}).')


def hosting(value):
    """A repository hosting's slug, by slug or name."""
    return pick(RepositoryHosting.objects.all(), value, 'repository hosting').slug


def _new_repository(text, is_path):
    if is_path:
        name = text.rstrip('/').rsplit('/', 1)[-1]
        return {'name': name, 'hosting': RepositoryHosting.LOCAL, 'local_path': text.rstrip('/')}
    remote = parse_remote(text)
    name = remote[1] if remote else text.rstrip('/').rsplit('/', 1)[-1].removesuffix('.git')
    host = text.split('://', 1)[-1].split('@', 1)[-1].split('/', 1)[0].split(':', 1)[0].lower()
    if remote:
        hosting = RepositoryHosting.GITHUB
    else:
        # A hosting whose slug is in the remote's host name (bitbucket.org → bitbucket), else local.
        slugs = RepositoryHosting.objects.values_list('slug', flat=True)
        hosting = next((slug for slug in slugs if slug and slug in host), RepositoryHosting.LOCAL)
    return {'name': name, 'hosting': hosting, 'remote_url': text}


def _check(serializer, what):
    if not serializer.is_valid():
        raise ToolError(f'Can’t create that {what}: {errors_text(serializer.errors)}')


def errors_text(errors):
    """A DRF error dict as one line: "urls: … ; group: …"."""
    if isinstance(errors, drf.ValidationError):
        errors = errors.detail
    parts = []
    if isinstance(errors, dict):
        for field, value in errors.items():
            text = '; '.join(str(v) for v in value) if isinstance(value, list) else str(value)
            parts.append(text if field == 'non_field_errors' else f'{field}: {text}')
    elif isinstance(errors, list):
        parts = [str(v) for v in errors]
    else:
        parts = [str(errors)]
    return ' '.join(parts)
