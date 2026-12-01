"""Swagger UI (/api/docs/) under the site's Content-Security-Policy.

drf-spectacular's split view already keeps the start-up code out of the page,
and templates/web/api_docs.html its inline <style>. What is left is two icons
that Swagger UI's stylesheet draws as data: images (the copy button, an arrow),
which img-src 'self' blocks.

Only this page allows data: images, and only images: a data: image runs no code
and requests nothing from another site. The policy is derived from the site's
own, so every other directive stays as strict; the middleware keeps a header a
view sets (setdefault).
"""

from django.conf import settings
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import SpectacularSwaggerSplitView

SITE_IMAGES = "img-src 'self'"


def docs_policy(policy: str) -> str:
    # Fails instead of serving the page without a policy if the site's policy
    # stops having this exact directive.
    if SITE_IMAGES not in policy.split("; "):
        raise ValueError(f"No {SITE_IMAGES!r} directive in {policy!r}")
    return policy.replace(SITE_IMAGES, f"{SITE_IMAGES} data:")


class ApiDocsView(SpectacularSwaggerSplitView):
    template_name = "web/api_docs.html"  # The package's, without its inline <style>.

    # Out of the schema, as the parent's get is: a page, not an API endpoint.
    @extend_schema(exclude=True)
    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response["Content-Security-Policy"] = docs_policy(settings.CONTENT_SECURITY_POLICY)
        return response
