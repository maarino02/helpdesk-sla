"""Checks on docker-compose.prod.yml that a mistake would otherwise reveal only on a server.

    uv run python scripts/check_prod_compose.py     (make prod-check, and CI)

It asks Docker Compose itself for the resolved file (docker compose config), so
it checks what Compose would run, not a reading of the YAML:

- only Caddy publishes ports: the database, Redis and Gunicorn stay on the
  project's network (Django trusts the proxy headers because of it);
- every secret is required: without it Compose refuses to start, instead of
  falling back to a value someone could guess;
- the application trusts exactly one proxy, so the login throttle counts each
  client's address and not Caddy's.

Only the standard library: it runs before any dependency is installed.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT / "docker-compose.prod.yml"
EXAMPLE = ROOT / ".env.prod.example"

SECRETS = [
    "DJANGO_SECRET_KEY",
    "JWT_SIGNING_KEY",
    "POSTGRES_PASSWORD",
    "HELPDESK_OWNER_PASSWORD",
    "HELPDESK_APP_PASSWORD",
]
REQUIRED = [*SECRETS, "IMAGE_TAG", "SITE_DOMAIN", "EMAIL_URL", "DEFAULT_FROM_EMAIL"]
APPLICATION = ["migrate", "web", "worker", "beat"]


def example_values():
    """The example file, with a value in place of each empty secret."""
    values = {}
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, _, value = line.partition("=")
            values[name] = value or f"test-{name.lower()}"
    return values


def compose_config(values):
    """docker compose config with only these variables: none from the shell or .env."""
    with tempfile.TemporaryDirectory() as folder:
        env_file = Path(folder) / "env"
        env_file.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
        environment = {
            name: value
            for name, value in os.environ.items()
            if name in {"PATH", "SYSTEMROOT", "HOME", "USERPROFILE", "DOCKER_HOST", "TEMP", "TMP"}
        }
        return subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "--env-file", str(env_file)]
            + ["config", "--format", "json"],
            capture_output=True,
            text=True,
            env=environment,
            check=False,
        )


def main():
    problems = []
    values = example_values()

    missing_in_example = [name for name in REQUIRED if name not in values]
    if missing_in_example:
        problems.append(f".env.prod.example does not list {missing_in_example}")

    result = compose_config(values)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        sys.exit("docker compose config failed with the example values")
    services = json.loads(result.stdout)["services"]

    published = sorted(name for name, service in services.items() if service.get("ports"))
    if published != ["caddy"]:
        problems.append(f"only caddy may publish ports, not {published}")

    for name in APPLICATION:
        proxies = services[name]["environment"].get("DRF_NUM_PROXIES")
        if proxies != "1":
            problems.append(f"{name}: DRF_NUM_PROXIES is {proxies!r}, not '1'")
    owner_url = [
        name
        for name, service in services.items()
        if "DATABASE_OWNER_URL" in service.get("environment", {})
    ]
    if owner_url != ["migrate"]:
        problems.append(f"only migrate may have the owner's credentials, not {owner_url}")

    for name in REQUIRED:
        without = {key: value for key, value in values.items() if key != name}
        if compose_config(without).returncode == 0:
            problems.append(f"{name} has a default: Compose starts without it")

    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"docker-compose.prod.yml: {len(services)} services, {len(REQUIRED)} required, OK")


if __name__ == "__main__":
    main()
