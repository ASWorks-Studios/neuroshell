"""Scope checks before each urllib request, including redirect destinations."""
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from core.scope_client import require_scope


class _ScopedRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require_scope('url', newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urlopen(url, data=None, timeout=30):
    require_scope('url', url.full_url if isinstance(url, Request) else url)
    # Bypass ambient HTTP_PROXY/HTTPS_PROXY environment variables so traffic
    # cannot be silently redirected to an unauthorized proxy outside scope.
    return build_opener(ProxyHandler({}), _ScopedRedirect()).open(url, data=data, timeout=timeout)
