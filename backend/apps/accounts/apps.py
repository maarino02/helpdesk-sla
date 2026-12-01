from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "apps.accounts"
    label = "accounts"
    verbose_name = "Cuentas"

    def ready(self):
        # Registers the OpenAPI description of RlsJWTAuthentication.
        from apps.accounts import schema  # noqa: F401
