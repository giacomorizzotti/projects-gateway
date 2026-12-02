"""Who is calling: the Bearer token Claude sends, checked against the OIDC provider.

The provider (OIDC_ISSUER) is the authorization server: Claude signs the user in there and asks
for a token bound to this connector (RFC 8707: `resource` = SITE_URL/mcp). Here each token is
checked twice, and both answers are cached a minute, keyed by a hash of the token:

1. At the provider's introspection endpoint (RFC 7662), authenticated as the connector's own
   confidential client: it must be active, issued for this connector (`aud`) and carry
   `openid`. A token issued for another app is refused, so it can't be replayed here.
2. At its userinfo endpoint, exactly like the web login (accounts.authentication): the `sub`
   picks the local user, bound at their first login, and only users added with add_user get in.

A token revoked at the provider stays usable here for up to a minute. Tokens are never logged.
"""
import hashlib
import logging
import time

import requests
from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.cache import cache
from mcp.server.auth.provider import AccessToken
from rest_framework.exceptions import AuthenticationFailed

from accounts import oidc
from accounts.authentication import user_for, userinfo

logger = logging.getLogger(__name__)

CACHE_SECONDS = 60
REQUIRED_SCOPE = 'openid'
TIMEOUT = 10


def resource_url():
    """The connector's address: its resource identifier, which tokens must be issued for."""
    return f'{settings.SITE_URL}/mcp' if settings.SITE_URL else ''


class IntrospectionVerifier:
    """The MCP SDK's TokenVerifier: an AccessToken for a good token, None otherwise (the SDK
    then answers 401 and Claude signs in again). Never raises: a provider outage is a 401 too."""

    def __init__(self, resource=None):
        self.resource = resource or resource_url()

    async def verify_token(self, token):
        # The ORM and requests are synchronous; thread_sensitive keeps the database in one thread.
        return await sync_to_async(self.verify, thread_sensitive=True)(token)

    def verify(self, token):
        key = 'mcp-token:' + hashlib.sha256(token.encode()).hexdigest()
        cached = cache.get(key)
        if cached is not None:
            return cached
        access = self._check(token)
        if access is not None:
            seconds = CACHE_SECONDS
            if access.expires_at:
                seconds = min(seconds, access.expires_at - time.time())
            if seconds > 0:
                cache.set(key, access, seconds)
        return access

    def _check(self, token):
        data = self._introspect(token)
        if data is None or not self._accepted(data):
            return None
        try:
            info = userinfo(token)
        except AuthenticationFailed as e:
            logger.warning('Connector: userinfo refused an introspected token (%s).', e.detail)
            return None
        subject = info.get('sub')
        if not isinstance(subject, str) or not subject:
            return None
        user = user_for(oidc.issuer(), subject, info)
        if user is None or not user.is_active:
            logger.info('Connector: no local user for sub %r.', subject)
            return None
        exp = data.get('exp')
        return AccessToken(
            token=token,
            client_id=str(data.get('client_id') or ''),
            scopes=(data.get('scope') or '').split(),
            expires_at=exp if isinstance(exp, int) else None,
            resource=self.resource,
            subject=subject,
            claims={'user_id': user.pk},
        )

    def _introspect(self, token):
        try:
            endpoint = oidc.introspection_endpoint()
        except oidc.DiscoveryError as e:
            logger.error('Connector: %s', e)
            return None
        credentials = (settings.MCP_INTROSPECTION_CLIENT_ID, settings.MCP_INTROSPECTION_CLIENT_SECRET)
        try:
            resp = requests.post(endpoint, data={'token': token}, auth=credentials, timeout=TIMEOUT)
        except requests.RequestException as e:
            logger.warning('Connector: token introspection failed (%s).', e.__class__.__name__)
            return None
        if resp.status_code != 200:
            logger.warning('Connector: token introspection answered %s.', resp.status_code)
            return None
        try:
            data = resp.json()
        except ValueError:
            logger.warning('Connector: token introspection answered something that is not JSON.')
            return None
        return data if isinstance(data, dict) else None

    def _accepted(self, data):
        if data.get('active') is not True:
            return False
        audiences = data.get('aud') or []
        if isinstance(audiences, str):
            audiences = [audiences]
        if not any(_same_url(aud, self.resource) for aud in audiences):
            logger.info('Connector: refused a token issued for %r.', audiences)
            return False
        return REQUIRED_SCOPE in (data.get('scope') or '').split()


def _same_url(a, b):
    return isinstance(a, str) and a.rstrip('/') == b.rstrip('/')
