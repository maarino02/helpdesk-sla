"""How the OpenAPI schema describes this app's authentication.

drf-spectacular describes simplejwt's JWTAuthentication as a Bearer scheme, but
only that exact class: RlsJWTAuthentication is a subclass (it builds the
row-level security context), so without this the schema would say every
endpoint has no authentication. Registered by importing this module in
AccountsConfig.ready().
"""

from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme


class RlsJWTScheme(SimpleJWTScheme):
    target_class = "apps.accounts.authentication.RlsJWTAuthentication"
