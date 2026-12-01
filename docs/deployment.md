# Deployment

How to run HelpDesk SLA as in production: the whole application on one machine
with Docker Compose, behind Caddy with HTTPS. The same files work on any Linux
server with Docker and on your own computer, where it is the way to try the
production setup before deploying it.

The project has no public instance: hosting with an always-on Celery worker and
beat has a cost, and this is a portfolio project. Everything here has been run
end to end on a local machine with `SITE_DOMAIN=localhost`.

## Contents

- [What runs](#what-runs)
- [Requirements](#requirements)
- [First start](#first-start)
- [Trying it on your computer](#trying-it-on-your-computer)
- [Published images](#published-images)
- [Updating and rolling back](#updating-and-rolling-back)
- [Backups](#backups)
- [Rotating passwords and keys](#rotating-passwords-and-keys)
- [A real domain](#a-real-domain)
- [Security notes](#security-notes)
- [Known limits](#known-limits)

## What runs

[`docker-compose.prod.yml`](../docker-compose.prod.yml), with its own environment file
`.env.prod` (from [`.env.prod.example`](../.env.prod.example)):

```mermaid
flowchart LR
    internet((Internet)) -- "80, 443" --> caddy[caddy<br/>TLS, proxy]
    subgraph network [Compose network: no other published ports]
        caddy --> web[web<br/>Gunicorn + WhiteNoise]
        web --> db[(db<br/>PostgreSQL 17)]
        web --> redis[(redis)]
        worker[worker<br/>Celery] --> db
        worker --> redis
        beat[beat<br/>Celery] --> redis
        migrate[migrate<br/>one-off] --> db
    end
```

| Service | Image | Role |
|---|---|---|
| `caddy` | `caddy:2.11` | The only one with published ports. Gets and renews the certificate, redirects HTTP to HTTPS, forwards to `web`. |
| `web`, `worker`, `beat`, `migrate` | `ghcr.io/maarino02/helpdesk-sla:${IMAGE_TAG}` | The application [image](../Dockerfile), one role each ([entrypoint](../docker/entrypoint.sh)). |
| `db` | `postgres:17` | Creates the two database roles on its first start ([`roles.sql`](../docker/postgres/roles.sql)). |
| `redis` | `redis:8` | Celery broker and the cache of the login throttle. |

`migrate` applies the migrations as `helpdesk_owner` and exits; `web`, `worker` and
`beat` start only after it succeeds, and run as `helpdesk_app`, always under row-level
security. Differences from the development `docker-compose.yml`, on purpose:

- **No defaults for secrets.** Every password and key is `${VAR:?}`: if one is
  missing, Compose stops before starting anything.
- **Only Caddy publishes ports.** Django trusts `X-Forwarded-Proto` and
  `X-Forwarded-For` because nothing else can reach Gunicorn.
- **`DRF_NUM_PROXIES=1`**, fixed in the file, which defines that one proxy: the login
  throttle counts each client's address, not Caddy's.
- **Bounded logs:** 10 MB × 3 files per container.

`make prod-check` (and CI) verifies the first three with Docker Compose itself
([`scripts/check_prod_compose.py`](../scripts/check_prod_compose.py)).

## Requirements

- Docker Engine with the Compose plugin (Docker Desktop on Windows and macOS).
- About 1 GB of memory for the seven containers with the demo data.
- On a server: ports 80 and 443 open to the internet (Let's Encrypt checks port 80),
  only those and SSH in the firewall, and a DNS `A`/`AAAA` record for the domain.
- The repository at the version to deploy: Compose needs
  `docker-compose.prod.yml`, `docker/postgres/roles.sql` and `docker/caddy/Caddyfile`.

The `make prod-*` targets below are one Compose command each; without `make`, run the
command from the [Makefile](../Makefile).

## First start

1. Create the environment file and fill it in:

   ```sh
   cp .env.prod.example .env.prod
   chmod 600 .env.prod
   python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # once per secret
   ```

   Each variable is explained in the file. `IMAGE_TAG` picks the published image;
   `SITE_DOMAIN` is the host name without scheme.

2. Start everything. The first start creates the database and its roles, applies the
   migrations, and Caddy gets the certificate:

   ```sh
   make prod-up          # docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --wait
   ```

   To run the code of your checkout instead of a published image, build it first
   under the same name: `make prod-build`.

3. Optionally, the demo data (needs `DEMO_PASSWORD` in `.env.prod`):

   ```sh
   make prod-seed
   ```

4. Check it: `https://<SITE_DOMAIN>/` shows the login page, `/health/ready/` answers
   `200`, and `make prod-logs` shows the worker `ready` and beat sending tasks.

A Django superuser for the admin site, if wanted:

```sh
docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm web python manage.py createsuperuser
```

## Trying it on your computer

With `SITE_DOMAIN=localhost` (the example's value) the same steps give
`https://localhost/`. Caddy signs the certificate with its own local CA, so the
browser warns about it. To trust it instead, copy the CA certificate out of the
container and add it to the system's trusted roots:

```sh
docker compose -f docker-compose.prod.yml --env-file .env.prod cp caddy:/data/caddy/pki/authorities/local/root.crt caddy-root.crt
```

Keep `DJANGO_SECURE_HSTS_SECONDS=0` on localhost: the browser would remember it and
refuse `http://localhost` for the development server too. Ports 80 and 443 must be
free, and `make prod-down` stops everything (the data stays in the volumes).

## Published images

The `publish` job of the [CI workflow](../.github/workflows/ci.yml) pushes the image to
GitHub Container Registry, `ghcr.io/maarino02/helpdesk-sla`, after lint, tests and the
image checks pass on the same commit. Pull requests never publish.

| Event | Tags | Use |
|---|---|---|
| A commit on `main` | `sha-<7 characters>` | What `IMAGE_TAG` should point to: it never moves |
| | `main` | The latest commit on `main`; moves with every merge |
| A version tag `v1.2.3` | `1.2.3`, `1.2`, `latest` | Releases; `latest` only ever comes from one |

A release is a git tag on a commit of `main` that passed CI:

```sh
git tag -a v1.0.0 -m "v1.0.0"
git push origin v1.0.0
```

Each image carries OCI labels with its source repository and commit, a provenance
attestation (which workflow built it, from which commit) and an SBOM (the packages it
contains). To read them:

```sh
docker buildx imagetools inspect ghcr.io/maarino02/helpdesk-sla:<tag> --format "{{ json .Provenance }}"
docker buildx imagetools inspect ghcr.io/maarino02/helpdesk-sla:<tag> --format "{{ json .SBOM }}"
```

Only `linux/amd64` is built: Macs with Apple Silicon run it through emulation, and an
ARM build would multiply the build time for no server that needs it. Adding
`linux/arm64` to `platforms` is the change if one does.

A new package on GitHub Container Registry is private even when the repository is
public. After its first publish, it is made public once from the package's settings
(*Package settings* → *Danger Zone* → *Change visibility*), so that `docker pull`
works without signing in.

## Updating and rolling back

Each version is an image tag (see [Published images](#published-images); `make
prod-build` builds the current code instead). To deploy a version, set its tag and
start again; Compose replaces only the containers whose image changed, and
`migrate` runs before the new `web`, `worker` and `beat`:

```sh
# .env.prod: IMAGE_TAG=<new tag>
docker compose -f docker-compose.prod.yml --env-file .env.prod pull
make prod-up
```

There is a short interruption while `web` is replaced. The migrations of a version
must work with the code of the previous one only if zero downtime matters, which it
does not here.

Rolling back is setting the previous `IMAGE_TAG` and `make prod-up` again, with one
condition: **migrations are not undone**. If the newer version changed the schema in a
way the older code cannot use, first migrate back to the last migration the older
version knows, with the newer image still in place:

```sh
docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm migrate <app> <migration>
```

Restoring a backup is the way back from a migration that cannot be reversed.

## Backups

`pg_dump` from inside the `db` container, as the superuser, in the custom format and
with `--create`, which keeps the database's own privileges (such as the `TEMPORARY`
revoked by migration `core 0004`):

```sh
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T db pg_dump -Fc --create helpdesk > helpdesk-$(date +%F).dump
```

The dump has the tables, data, policies and grants, but not the roles, which belong
to the cluster. To restore on an empty volume:

1. Start only the database, on an empty `pgdata` volume: its first start creates the
   roles and an empty `helpdesk` database.
2. Replace that empty database with the dump, then start the rest:

   ```sh
   P="docker compose -f docker-compose.prod.yml --env-file .env.prod"
   $P up -d --wait db
   $P cp helpdesk-2026-12-01.dump db:/tmp/helpdesk.dump
   $P exec db dropdb helpdesk
   $P exec db pg_restore --create --exit-on-error --dbname postgres /tmp/helpdesk.dump
   make prod-up
   ```

This was tested on a fresh cluster: row-level security (`FORCE` included), the
database privileges and the data came back, and `helpdesk_app` saw no row without a
context. Nothing makes backups automatically; on a server, a daily `cron` job with
the `pg_dump` line and a copy off the machine would be the minimum.

## Rotating passwords and keys

**Database roles.** `roles.sql` converges both roles to the passwords in the
environment, so rotating is changing `.env.prod` and running it again. The `db`
container has to be recreated first, to receive the new values:

```sh
P="docker compose -f docker-compose.prod.yml --env-file .env.prod"
# .env.prod: new HELPDESK_OWNER_PASSWORD and HELPDESK_APP_PASSWORD
$P up -d --wait db
$P exec db psql -f /docker-entrypoint-initdb.d/10-roles.sql
make prod-up
```

The script turns statement logging off for its own session before any password is
sent, whatever the server's logging settings, so the passwords never reach the
PostgreSQL log. `POSTGRES_PASSWORD` is only read when the volume is created; change
it with `ALTER ROLE postgres PASSWORD ...` in `psql`.

**`JWT_SIGNING_KEY`.** Every access and refresh token becomes invalid: everyone signs
in again. **`DJANGO_SECRET_KEY`**: admin sessions and password reset links become
invalid. Both are separate on purpose ([ADR-0004](adr/0004-rls-request-context.md)),
so one can be rotated without the other.

## A real domain

What changes from localhost:

1. A DNS record for the domain pointing to the server, and ports 80 and 443 open.
   Caddy gets the Let's Encrypt certificate on its first start; its volume keeps it,
   since Let's Encrypt limits how many certificates it issues per domain and week.
2. `SITE_DOMAIN=<domain>`. The links in the emails follow it.
3. **HSTS**, once HTTPS works: `DJANGO_SECURE_HSTS_SECONDS=3600` first, then
   `31536000` (a year). `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=true` only if every
   subdomain of that domain is served over HTTPS; never on a shared domain such as a
   free dynamic DNS name. Preload is deliberately not offered (`security.W021` is
   silenced in `prod.py`): it is a commitment for the whole domain that takes months
   to undo.
4. **Email.** The example writes emails to the worker log (`consolemail://`), which
   suits the demo: its accounts use example domains. Real delivery needs
   `EMAIL_URL=smtp+tls://...` and a `DEFAULT_FROM_EMAIL` on a domain with SPF and
   DKIM records, or the messages end up in spam.

CI runs `manage.py check --deploy` on the image with that configuration (HSTS on), and
fails on any warning.

## Security notes

- **Exposed:** ports 80 and 443 of Caddy. PostgreSQL, Redis and Gunicorn have no
  published port.
- **Database roles:** the application connects as `helpdesk_app`, without
  `BYPASSRLS`; only the one-off `migrate` service has the owner's credentials. Since
  `core 0004`, no role but the owner may create temporary objects, which closes
  `pg_temp`, the one place where the application role could still create a function.
- **Secrets** are environment variables, visible to anyone who can run
  `docker inspect` on the server. Docker secrets (files mounted in the containers)
  would hide them; it needs the settings to read `*_FILE` variables, and is left as an
  improvement.
- **Headers:** CSP, `X-Frame-Options`, `nosniff`, `Referrer-Policy` and HSTS come from
  Django, so they are the same behind any proxy. The refresh cookie is `Secure`,
  `HttpOnly`, `SameSite=Strict` ([ADR-0006](adr/0006-browser-tokens-refresh-cookie.md)).

## Known limits

- **One machine.** No replicas, no failover; a server outage is an outage.
- **Redis without a volume.** Recreating the container loses the queued tasks. Beat
  sends the periodic ones again; a notification queued at that moment is lost, the
  same gap [Background jobs](background-jobs.md#known-limits) describes for a broker
  outage.
- **No automatic backups or monitoring** beyond the containers' healthchecks.
- **A short interruption** on each update, while `web` is replaced.
- **Images pile up.** Every commit on `main` adds one to the registry and nothing
  deletes them; a scheduled job removing untagged and old `sha-` images would be the
  next step.
