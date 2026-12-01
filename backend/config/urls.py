from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from apps.web.api_docs import ApiDocsView

urlpatterns = [
    path("admin/", admin.site.urls),
    # The OpenAPI schema and Swagger UI to try the API from the browser
    # (apps/web/api_docs.py: how the page fits the Content-Security-Policy).
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/docs/", ApiDocsView.as_view(url_name="api-schema"), name="api-docs"),
    path("api/", include("apps.accounts.urls")),
    path("api/", include("apps.organizations.urls")),
    path("api/", include("apps.tickets.urls")),
    path("api/", include("apps.analytics.urls")),
    path("", include("apps.core.urls")),
    path("", include("apps.web.urls")),
]
