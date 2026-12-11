"""Backups the agents upload to the gateway: how a server's backups leave it without SSH.

An agent uploads one run to a target "stored by the gateway", over HTTPS, with its own token
and a one-time ticket that its check-in gave it because the job was due. The agent encrypts
the file first, with `age`, to recipients in its own config: the gateway can neither read it
nor change who can, so a stolen gateway gives away nothing. The gateway refuses anything that
isn't an age file, names the file itself, checks its size and checksum, writes only while the
marker file is in the upload folder (a share that dropped must not fill the local disk), and
prunes by age, never by count alone, so a flood of uploads can't push the good copies out.
"""
import hashlib
import os
import re
import secrets
import shutil
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from .models import UploadTicket

MARKER = '.projects-gateway-uploads'
AGE_HEADER = b'age-encryption.org/v1\n'
TICKET_LIFE = timedelta(hours=6)
SPARE = 1024 ** 3                       # leave 1 GB free on the share
CHUNK = 1 << 20
# What the agent may say about the file's type: kept after the name the gateway gives it.
SUFFIX = re.compile(r'^(\.[A-Za-z0-9]{1,10}){1,4}$')
SHA256 = re.compile(r'^[0-9a-f]{64}$')


class UploadError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def root():
    value = settings.BACKUP_UPLOAD_ROOT
    return Path(value).resolve() if value else None


def inside_root(path):
    """`path`, resolved, if it's inside the upload folder; otherwise None."""
    base = root()
    if base is None or not path:
        return None
    resolved = Path(path).resolve()
    return resolved if resolved == base or base in resolved.parents else None


def problem(target):
    """Why the gateway can't store into `target` now, or ''."""
    if root() is None:
        return 'uploads aren’t set up on the gateway (BACKUP_UPLOAD_ROOT)'
    if not (root() / MARKER).is_file():
        return f'the upload folder has no {MARKER}: is the share mounted?'
    if inside_root(target.path) is None:
        return f'{target.path} is outside the upload folder'
    return ''


# Tickets

def issue_tickets(job, targets):
    """Fresh tickets for a due job's gateway targets, replacing any left: [{target, ticket}]."""
    UploadTicket.objects.filter(job=job).delete()
    expires = timezone.now() + TICKET_LIFE
    out = []
    for target in targets:
        token = secrets.token_urlsafe(32)
        UploadTicket.objects.create(job=job, target=target, token_hash=_hash(token), expires_at=expires)
        out.append({'target': target.id, 'ticket': token})
    return out


def take_ticket(job, target, token):
    """Whether `token` is a live ticket for this job and target. Either way it's spent."""
    if not token:
        return False
    deleted, _ = UploadTicket.objects.filter(job=job, target=target, token_hash=_hash(token),
                                             expires_at__gt=timezone.now()).delete()
    return deleted > 0


# Files

def job_dir(job, target):
    base = inside_root(target.path)
    if base is None:
        return None
    directory = (base / job.folder).resolve()
    return directory if directory == base or base in directory.parents else None


def job_files(job, directory):
    """This job's uploads in `directory`, oldest first (the stamp in the name sorts them)."""
    prefix = f'{job.prefix}_UP_'
    try:
        return sorted(p for p in directory.iterdir()
                      if p.is_file() and p.name.startswith(prefix) and not p.name.endswith('.part'))
    except OSError:
        return []


def prune(job, target, directory, now=None):
    """Delete the job's uploads older than the target's keep_days, never its newest `keep`."""
    if not target.keep_days:
        return []
    limit = (now or timezone.now()).timestamp() - target.keep_days * 86400
    gone = []
    for path in job_files(job, directory)[:-max(target.keep, 1)]:
        if path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)
            gone.append(path.name)
    return gone


def store(request, job, target, sha256, suffix):
    """Write the request's body into the target, checked: {path, size}. Raises UploadError."""
    why = problem(target)
    if why:
        raise UploadError(503, why)
    if suffix and not SUFFIX.match(suffix):
        raise UploadError(400, f'suffix "{suffix}" is not allowed')
    if not SHA256.match(sha256 or ''):
        raise UploadError(400, 'X-Content-SHA256 must be the file’s SHA-256, in hex')
    try:
        length = int(request.META.get('CONTENT_LENGTH') or '')
    except ValueError:
        raise UploadError(411, 'Content-Length is needed')
    if length <= len(AGE_HEADER):
        raise UploadError(400, 'the upload is empty')
    if length > settings.BACKUP_UPLOAD_MAX_BYTES:
        raise UploadError(413, f'larger than BACKUP_UPLOAD_MAX_BYTES ({settings.BACKUP_UPLOAD_MAX_BYTES})')
    directory = job_dir(job, target)
    if directory is None:
        raise UploadError(400, f'folder "{job.folder}" is not allowed')
    directory.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(directory).free < length + SPARE:
        raise UploadError(507, f'not enough space left on {target.name}')
    name = f'{job.prefix}_UP_{timezone.localtime():%Y%m%d%H%M%S}{suffix}.age'
    dest = directory / name
    if dest.exists():
        raise UploadError(409, f'{name} exists already')
    part = directory / f'{name}.part'
    digest, size, head = hashlib.sha256(), 0, b''
    try:
        with open(part, 'wb') as out:
            while size < length:
                chunk = request.read(min(CHUNK, length - size))
                if not chunk:
                    break
                if len(head) < len(AGE_HEADER):
                    head += chunk[:len(AGE_HEADER) - len(head)]
                    if not AGE_HEADER.startswith(head):
                        raise UploadError(400, 'not an age-encrypted file: the gateway only stores encrypted backups')
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        if size != length:
            raise UploadError(400, f'got {size} bytes of {length}')
        if digest.hexdigest() != sha256:
            raise UploadError(400, 'the checksum doesn’t match: the file changed on the way')
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    prune(job, target, directory)
    return {'path': str(dest), 'size': size}


# What the Backups page and "needs attention" show

def space(target):
    """{free, total}, or {error}: like the agents report for their own targets."""
    why = problem(target)
    if why:
        return {'error': why}
    try:
        u = shutil.disk_usage(inside_root(target.path) if Path(target.path).exists() else root())
    except OSError as e:
        return {'error': e.strerror or str(e)}
    return {'free': u.free, 'total': u.total}


def usage(job, target):
    directory = job_dir(job, target)
    if directory is None or problem(target):
        return None
    files = job_files(job, directory)
    return {'count': len(files), 'bytes': sum(f.stat().st_size for f in files)}
