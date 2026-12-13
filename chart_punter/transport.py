"""Do not forward provider or data credentials across redirect authorities."""

import urllib.parse
import urllib.request


class SameAuthorityRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            raise ValueError("Cross-authority redirect refused; use the intended endpoint explicitly")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_request(request, timeout):
    return urllib.request.build_opener(SameAuthorityRedirect()).open(request, timeout=timeout)
