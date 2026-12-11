"""The API the backup agents call, with their own token ("Authorization: Agent <token>"),
never a user's login. An agent only ever sees its own platform's jobs and targets.

    POST /api/agent/checkin/   {version, hostname}       → the plan: targets, jobs, which are due
    POST /api/agent/runs/      one run's report           → 201
    POST /api/agent/report/    {disk, usage}              → 204
    POST /api/agent/upload/?job=&target=&suffix=   an encrypted run → 201 (uploads.py)
"""
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework import serializers
from rest_framework.authentication import BaseAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from . import uploads
from .models import BackupAgent, BackupJob, BackupRun, BackupTarget
from .planning import is_due, max_source_age_hours

KEYWORD = 'Agent'


class AgentAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = request.META.get('HTTP_AUTHORIZATION', '')
        if not header.startswith(f'{KEYWORD} '):
            return None
        token = header[len(KEYWORD) + 1:].strip()
        agent = BackupAgent.objects.select_related('platform').filter(token_hash=BackupAgent.hash(token)).first()
        if agent is None:
            raise AuthenticationFailed('Unknown agent token.')
        return None, agent

    def authenticate_header(self, request):
        return KEYWORD


class IsAgent(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.auth, BackupAgent)


def agent_view(methods):
    def wrap(func):
        return api_view(methods)(authentication_classes([AgentAuthentication])(permission_classes([IsAgent])(func)))
    return wrap


def _target(t):
    return {'id': t.id, 'name': t.name, 'path': t.path, 'mount': t.mount, 'keep': t.keep,
            'stored_by': BackupTarget.StoredBy.AGENT}


def _gateway_target(t):
    # Where the gateway keeps it is none of the agent's business.
    return {'id': t.id, 'name': t.name, 'stored_by': BackupTarget.StoredBy.GATEWAY}


@agent_view(['POST'])
def checkin(request):
    agent = request.auth
    agent.last_seen_at = timezone.now()
    agent.version = str(request.data.get('version', ''))[:20]
    agent.hostname = str(request.data.get('hostname', ''))[:100]
    agent.save(update_fields=['last_seen_at', 'version', 'hostname'])
    # All of them, scheduled or not: "Back up now" works on both, and the agent reports
    # what each one keeps in each target. Not one awaiting approval: the agent never hears of it.
    jobs = (BackupJob.objects.filter(platform=agent.platform, approved=True)
            .prefetch_related('job_targets__target'))
    targets = {t.id: t for t in agent.platform.backup_targets.filter(stored_by=BackupTarget.StoredBy.AGENT)}
    uploaded = {}
    out = []
    for job in jobs:
        due, requested = is_due(job, agent.last_seen_at)
        to_gateway = [jt.target for jt in job.job_targets.all() if jt.target.stored_by == BackupTarget.StoredBy.GATEWAY]
        uploaded.update((t.id, t) for t in to_gateway)
        out.append({
            'id': job.id, 'slug': job.slug, 'name': job.name, 'kind': job.kind, 'source': job.source,
            'credentials': job.credentials, 'excludes': job.excludes, 'folder': job.folder,
            'prefix': job.prefix, 'targets': [jt.target_id for jt in job.job_targets.all()],
            'due': due, 'requested': requested, 'max_age_hours': max_source_age_hours(job),
            # One ticket per gateway target, only for a run that's due: no other upload is taken.
            'uploads': uploads.issue_tickets(job, to_gateway) if due and to_gateway else [],
        })
    return Response({'platform': agent.platform.slug, 'jobs': out,
                     'targets': [_target(t) for t in targets.values()] + [_gateway_target(t) for t in uploaded.values()]})


class RunReport(serializers.Serializer):
    job = serializers.IntegerField()
    started_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField()
    status = serializers.ChoiceField(choices=BackupRun.Status.choices)
    size = serializers.IntegerField(required=False, allow_null=True)
    sha256 = serializers.CharField(required=False, allow_blank=True, max_length=64)
    files = serializers.ListField(child=serializers.DictField(), required=False)
    error = serializers.CharField(required=False, allow_blank=True)
    requested = serializers.BooleanField(required=False, default=False)


@agent_view(['POST'])
def report_run(request):
    data = RunReport(data=request.data)
    data.is_valid(raise_exception=True)
    v = data.validated_data
    job = BackupJob.objects.filter(pk=v['job'], platform=request.auth.platform).first()
    if job is None:
        return Response({'detail': 'No such job on this platform.'}, status=404)
    files = [{'target': f.get('target'), 'path': str(f.get('path', ''))[:500], 'ok': bool(f.get('ok')),
              'error': str(f.get('error', ''))[:300]} for f in v.get('files', [])]
    run = BackupRun.objects.create(
        job=job, started_at=v['started_at'], finished_at=v['finished_at'], status=v['status'],
        size=v.get('size'), sha256=v.get('sha256', ''), files=files, error=v.get('error', '')[:2000],
        requested=v.get('requested', False))
    return Response({'id': run.id}, status=201)


@agent_view(['POST'])
def report(request):
    """Free space per target and what each job keeps there, after the agent's runs."""
    agent = request.auth
    disk, usage = request.data.get('disk'), request.data.get('usage')
    if isinstance(disk, dict):
        agent.disk = disk
    if isinstance(usage, dict):
        agent.usage = usage
    agent.last_seen_at = timezone.now()
    agent.save(update_fields=['disk', 'usage', 'last_seen_at'])
    return Response(status=204)


def _id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@csrf_exempt
def upload(request):
    """One run of a job, encrypted by the agent, into one of its gateway targets. The body is
    the file itself (not a form), read in chunks: a dump can be large. Plain Django, not DRF,
    so nothing parses or buffers the body."""
    if request.method != 'POST':
        return JsonResponse({'detail': 'POST only.'}, status=405)
    try:
        auth = AgentAuthentication().authenticate(request)
    except AuthenticationFailed as e:
        return JsonResponse({'detail': str(e.detail)}, status=401)
    if auth is None:
        return JsonResponse({'detail': 'An agent token is needed.'}, status=401)
    agent = auth[1]
    job = BackupJob.objects.filter(pk=_id(request.GET.get('job')), platform=agent.platform, approved=True).first()
    target = BackupTarget.objects.filter(pk=_id(request.GET.get('target')),
                                         stored_by=BackupTarget.StoredBy.GATEWAY).first()
    if job is None or target is None or not job.job_targets.filter(target=target).exists():
        return JsonResponse({'detail': 'No such job and gateway target for this agent.'}, status=404)
    if not uploads.take_ticket(job, target, request.headers.get('X-Upload-Ticket', '')):
        return JsonResponse({'detail': 'No valid ticket: the gateway takes an upload only for a run that’s due.'},
                            status=403)
    try:
        stored = uploads.store(request, job, target, request.headers.get('X-Content-SHA256', ''),
                               request.GET.get('suffix', ''))
    except uploads.UploadError as e:
        return JsonResponse({'detail': str(e)}, status=e.status)
    except OSError as e:
        return JsonResponse({'detail': f'Could not store it: {e.strerror or e}'}, status=500)
    return JsonResponse(stored, status=201)
