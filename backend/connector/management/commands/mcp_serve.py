"""Run the Claude connector (connector/server.py): the compose service `mcp` in production.

    manage.py mcp_serve                          # behind the reverse proxy, at SITE_URL/mcp
    manage.py mcp_serve --dev-user <username> --port 8011   # development: no auth, 127.0.0.1 only

--dev-user is a command-line option on purpose, not a setting: .env is shared by the dev server
and the containers, and a setting left in it would turn production's auth off.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from connector import server


class Command(BaseCommand):
    help = 'Run the Claude connector (a remote MCP server over the catalog).'

    def add_arguments(self, parser):
        parser.add_argument('--port', type=int, default=8000)
        parser.add_argument('--host', default='0.0.0.0',
                            help='Where to listen (the container’s port is published on 127.0.0.1 only).')
        parser.add_argument('--dev-user', metavar='USERNAME',
                            help='Development only (DJANGO_DEBUG=True): no auth, act as this user, '
                                 'listen on 127.0.0.1.')

    def handle(self, *args, port, host, dev_user, **options):
        import uvicorn

        if dev_user:
            if not settings.DEBUG:
                raise CommandError('--dev-user turns authentication off: development only (DJANGO_DEBUG=True).')
            self.stdout.write(f'Connector without auth, as {dev_user}: http://127.0.0.1:{port}/mcp')
            uvicorn.run(server.dev_app(dev_user), host='127.0.0.1', port=port)
            return

        missing = server.missing_settings()
        if missing:
            raise CommandError(f'The connector needs {", ".join(missing)} in .env.')
        # Only the reverse proxy reaches the published port, so its X-Forwarded-For is
        # trusted for the access log's client address.
        uvicorn.run(server.http_app(), host=host, port=port, proxy_headers=True, forwarded_allow_ips='*')
