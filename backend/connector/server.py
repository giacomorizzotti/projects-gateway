"""The Claude connector: a remote MCP server over the catalog (`manage.py mcp_serve`).

Claude calls it at SITE_URL/mcp from its own servers, as a custom connector added once in
claude.ai; it then works in every Claude session of that account, Claude Code included.
Streamable HTTP, stateless, plain JSON answers: nothing lives in memory between requests, so a
restart drops nobody.

The tools (tools.py) run inside the gateway, on the ORM, in Django's thread (asgiref's
thread-sensitive executor): the database is only ever touched from one thread, as in a WSGI
worker, and the request's signed-in user travels with the call.
"""
import functools
import inspect
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth.models import User
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from accounts import oidc
from . import tools
from .auth import IntrospectionVerifier, resource_url

INSTRUCTIONS = """\
Projects Gateway: the catalog of the user's web projects. For each project: where it runs \
(environments with their URLs, platform, path, runtime, branch and deploy; a planned one isn't \
live yet), its repositories, \
technologies and services, and how projects depend on each other (an app on its API or on \
the login server; a site on a UI library through a CDN version, a symlink or a git clone). \
The gateway health-checks every URL and shows what needs attention.

Keep it true. After you change how a project runs or is built (an environment or URL added or \
moved, a new path or deploy method, a repository, a technology, how it includes another \
project, where a domain is renewed or its DNS edited), call get_project for it and update the \
gateway with update_project, update_repository, set_environment, set_dependency or set_domain. \
To tell which project a folder or site is, search with its path or URL.

Everything is named by slug or name, never by id: get_catalog lists the groups, platforms, \
clients, technologies, services and projects. A name that matches more than one thing is \
refused with the candidates; pass the slug then. The user approves every write and reads its \
arguments, so names tell them what will happen. Writes never delete anything (that's done in \
the web app), and each one is recorded in the gateway's change log with the values before \
and after.

Never write secrets into it (passwords, keys, tokens, .env values): say where they live \
instead.

Projects and platforms can have docs: Markdown documents longer than their notes (a project's \
runbook, architecture, decisions; a server's setup, scheduled jobs, restore steps). get_project \
lists a project's docs and those of the platforms it runs on, get_catalog every platform's, and \
get_project_doc reads one (pass project or platform). When your work changes what a doc says, \
update it with set_project_doc in the same piece of work.

Backups: get_project lists a project's backup jobs and their last runs; get_catalog lists the \
platforms whose backup agent runs jobs, with their targets. After you set up a database or a \
folder worth keeping on such a platform, propose a job with set_backup_job. A new job waits \
for the user's approval in the web app, and nothing runs it before; once approved, only its \
notes change through here.

The user's coding standards are here too: how they want code written, secured, tested, \
documented and deployed. Before you write, change or review code in one of the user's \
projects, call get_standards with the project (or with its technologies, for a project not in \
the catalog yet) and follow them. Only the user changes them, in the web app.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
CREATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
# Destructive: a new value replaces the old one (the change log keeps it).
UPDATE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)

TOOLS = [
    (tools.get_catalog, 'Get catalog', READ_ONLY),
    (tools.search, 'Search', READ_ONLY),
    (tools.get_project, 'Get project', READ_ONLY),
    (tools.get_standards, 'Get coding standards', READ_ONLY),
    (tools.get_project_doc, 'Get project doc', READ_ONLY),
    (tools.create_project, 'Create project', CREATE),
    (tools.update_project, 'Update project', UPDATE),
    (tools.update_repository, 'Update repository', UPDATE),
    (tools.set_environment, 'Set environment', UPDATE),
    (tools.set_dependency, 'Set dependency', UPDATE),
    (tools.set_domain, 'Set domain', UPDATE),
    (tools.set_backup_job, 'Propose or change a backup job', UPDATE),
    (tools.set_project_doc, 'Set project doc', UPDATE),
]
# What Claude asks the provider for, as the web app does: `profile` carries the username claim.
SCOPES = oidc.SCOPE.split()


def token_user():
    """The user the request's token was checked for (auth.IntrospectionVerifier)."""
    access = get_access_token()
    user_id = (access.claims or {}).get('user_id') if access else None
    user = User.objects.filter(pk=user_id, is_active=True).first() if user_id else None
    if user is None:
        raise ToolError('Your account isn’t allowed in any more.')
    return user


def create_server(resolve_user, **server_options):
    """The MCP server. `resolve_user()` returns the user a call acts for (it runs in Django's
    thread); `server_options` go to MCPServer as they are (the token verifier and auth)."""
    accepted = {}
    server = MCPServer(name='projects-gateway', title='Projects Gateway', instructions=INSTRUCTIONS,
                       middleware=[RejectUnknownArguments(accepted)], **server_options)
    for fn, title, annotations in TOOLS:
        server.tool(title=title, annotations=annotations)(_in_django_thread(fn, resolve_user))
        accepted[fn.__name__] = set(inspect.signature(fn).parameters)
    return server


def _in_django_thread(fn, resolve_user):
    """`fn` as the coroutine the SDK awaits, run in Django's thread with the call's user set.
    functools.wraps keeps fn's name, docstring and signature, which make the tool's schema."""
    def call(kwargs):
        token = tools.current_user.set(resolve_user())
        try:
            return fn(**kwargs)
        finally:
            tools.current_user.reset(token)

    @functools.wraps(fn)
    async def tool(**kwargs):
        return await sync_to_async(call, thread_sensitive=True)(kwargs)
    return tool


class RejectUnknownArguments:
    """Refuse a tool call carrying an argument the tool doesn't have. The SDK would silently
    drop it, and a conversation still holding an older tool list (an argument renamed since)
    would then get the wrong write. An error naming the real arguments lets Claude correct
    itself."""

    def __init__(self, accepted):
        self.accepted = accepted

    async def __call__(self, ctx, call_next):
        if ctx.method == 'tools/call' and isinstance(ctx.params, dict):
            known = self.accepted.get(ctx.params.get('name'))
            unknown = sorted(set(ctx.params.get('arguments') or {}) - known) if known is not None else []
            if unknown:
                return CallToolResult(is_error=True, content=[TextContent(type='text', text=(
                    f'Unknown argument(s) {", ".join(unknown)}: nothing was done. This tool’s arguments may '
                    f'have changed; it takes {", ".join(sorted(known))}. Retry with those.'
                ))])
        return await call_next(ctx)


def dev_app(username):
    """No auth at all, as `username`: for trying the tools against the dev database. Only for
    a server bound to 127.0.0.1 (mcp_serve --dev-user); the SDK then also accepts loopback
    Host and Origin headers only."""
    def resolve_user():
        user = User.objects.filter(username=username, is_active=True).first()
        if user is None:
            raise ToolError(f'No active user "{username}" in this database (add_user).')
        return user
    server = create_server(resolve_user)
    return server.streamable_http_app(stateless_http=True, json_response=True, host='127.0.0.1')


def missing_settings():
    return [name for name, value in (
        ('SITE_URL', settings.SITE_URL),
        ('OIDC_ISSUER', settings.OIDC_ISSUER),
        ('MCP_INTROSPECTION_CLIENT_ID', settings.MCP_INTROSPECTION_CLIENT_ID),
        ('MCP_INTROSPECTION_CLIENT_SECRET', settings.MCP_INTROSPECTION_CLIENT_SECRET),
    ) if not value]


def http_app(token_verifier=None):
    """The real thing: every request needs a token the provider issued for SITE_URL/mcp.
    Without one the SDK answers 401 pointing at the protected resource metadata
    (/.well-known/oauth-protected-resource/mcp), which names OIDC_ISSUER as the place to sign in."""
    resource = resource_url()
    server = create_server(
        token_user,
        token_verifier=token_verifier or IntrospectionVerifier(resource),
        auth=AuthSettings(
            issuer_url=oidc.issuer(),
            resource_server_url=resource,
            required_scopes=SCOPES,
            validate_token_resource=True,
        ),
    )
    host = urlsplit(settings.SITE_URL).netloc
    return server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # DNS-rebinding protection: only the public host name, and no browser of another
        # origin. Claude calls from its servers, with no Origin.
        transport_security=TransportSecuritySettings(
            allowed_hosts=[host], allowed_origins=[f'https://{host}']),
    )
