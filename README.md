# HelpDesk SLA

[![CI](https://github.com/maarino02/helpdesk-sla/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/maarino02/helpdesk-sla/actions/workflows/ci.yml)

Multi-tenant helpdesk with SLA tracking in business hours, built with Django,
PostgreSQL Row-Level Security and Celery.

![A client opens a ticket; the agent assigns it, opens it and answers; the dashboard](docs/images/demo.gif)

> **Status:** complete, [v1.0.0](https://github.com/maarino02/helpdesk-sla/releases/tag/v1.0.0).
> There is no public instance: an always-on Celery worker and scheduler cost money, and
> this is a portfolio project. It runs on your machine in a few commands
> ([Try it locally](#try-it-locally)), as in production behind HTTPS with
> [one compose file](docs/deployment.md), or from the
> [published image](https://github.com/maarino02/helpdesk-sla/pkgs/container/helpdesk-sla).

## Overview

HelpDesk SLA is a support platform in the style of Zendesk or Jira Service Desk.
A support provider (agents and admins) handles incidents reported by several client
companies. Each client can only see its own tickets, and that isolation is enforced by
the database itself through PostgreSQL Row-Level Security, not only by application code.

Every ticket gets SLA deadlines for first response and resolution, measured in business
hours according to each client's support calendar, excluding weekends and holidays.
A background process watches those deadlines and raises alerts before they are breached.

## Where to look

Five minutes with the code? These are the parts that carry the design:

- **Tenant isolation in the database.** Shared schema with PostgreSQL Row-Level
  Security, `FORCE` included, and an application role without `BYPASSRLS`; the context
  is set per transaction from the JWT ([ADR-0001](docs/adr/0001-multitenancy-shared-schema-rls.md),
  [ADR-0004](docs/adr/0004-rls-request-context.md)). What every role sees in every
  table is tested with plain SQL in [`test_isolation.py`](backend/tests/test_isolation.py).
- **SLA in business time.** Pure functions over each client's calendar, holidays,
  daylight saving changes and pauses
  ([`business_time.py`](backend/apps/sla/business_time.py), [SLA and business time](docs/sla.md)),
  with property-based tests that found a real bug
  ([`test_business_time_properties.py`](backend/apps/sla/tests/test_business_time_properties.py)).
- **Hand-written SQL analytics.** Window functions, `GROUPING SETS`, a backlog rebuilt
  from the event history, and every index decision measured on 200,000 tickets
  ([`sql/`](backend/apps/analytics/sql/), [Analytics](docs/analytics.md#performance)).
- **One state machine.** Every transition goes through one service, which also tells
  the web which buttons to show ([`state_machine.py`](backend/apps/tickets/services/state_machine.py),
  [Ticket state machine](docs/state-machine.md)).
- **Tests that check the claims.** An OpenAPI schema validated against real responses
  ([`test_api_schema.py`](backend/tests/test_api_schema.py)), browser flows in Chromium
  that fail on any console error or CSP violation ([`tests/browser/`](backend/tests/browser/)),
  and a production stack with no default secret, checked in CI
  ([Deployment](docs/deployment.md)).

## Try it locally

With Docker, [uv](https://docs.astral.sh/uv/) and make ([details](#getting-started)):

```sh
cp .env.example .env
uv sync
make up          # PostgreSQL and Redis
make migrate     # the schema, as helpdesk_owner
make seed        # demo clients, accounts and six months of tickets (~2.5 min)
make run         # http://127.0.0.1:8000
```

Sign in with a [demo account](#demo-data), for example `agente@soporte.example` or
`cliente@alameda.example` (password `demo1234`), and try the API from the browser at
<http://127.0.0.1:8000/api/docs/>.

## Features

- Multi-tenant data isolation with PostgreSQL Row-Level Security
- Three roles: client, agent and admin
- Tickets with category, priority (low, medium, high, critical) and assignee
- Validated state machine: new → open → pending → resolved → closed
- Public comments and internal notes visible only to agents
- SLA policies per priority, calculated in business hours (weekends and holidays excluded)
- Full audit trail in an append-only events table
- Background alerts when a ticket is about to breach its SLA, or has breached it
- Automatic closing of resolved tickets the client does not reopen within 7 days
- Email notifications (plain text and HTML, with a link to the ticket) for status
  changes, SLA alerts and public comments, to the requester or to the support team
- Demo data: three clients with different calendars and months of realistic ticket
  history generated through the real services, plus a bulk mode for volume
- Analytics built on hand-written SQL: SLA compliance, response and resolution times,
  ticket aging, agent workload, category trends and a daily backlog rebuilt from the
  event history, with every index decision measured on 200,000 tickets
- Web interface without a build step: ticket list, ticket page with the conversation
  and the allowed transitions, and an analytics dashboard with Chart.js

## Screenshots

The web interface with the [demo data](#demo-data). The interface is in Spanish.

**Ticket list** (agent): open tickets from every client, with their SLA state.

![Ticket list seen by an agent, filtered by open status](docs/images/tickets.png)

**New ticket** (client): only clients open tickets; the service sets the number, the
SLA policy and the deadlines.

![The new ticket form, filled in by a client](docs/images/new-ticket.png)

**Ticket page** (agent): a public reply and an internal note, the transitions the state
machine allows, triage and the SLA deadlines.

![Ticket page seen by an agent, with an internal note and the triage panel](docs/images/ticket.png)

**The same ticket** (client): the reply but not the internal note, no triage, and no
status change while the ticket is open.

![The same ticket seen by the client, without the internal note](docs/images/ticket-client.png)

**Dashboard** (admin): the six analytics charts for the last six months.

![Analytics dashboard with six charts](docs/images/dashboard.png)

## Tech stack

| Layer             | Technology                                          |
|-------------------|-----------------------------------------------------|
| Backend           | Python, Django 5.2 LTS, Django REST Framework, JWT  |
| Database          | PostgreSQL 17 with Row-Level Security               |
| Background jobs   | Celery, Redis                                       |
| Frontend          | HTML, CSS, vanilla JavaScript, Chart.js             |
| API docs          | OpenAPI 3 (drf-spectacular), Swagger UI             |
| Testing & quality | pytest, Hypothesis, Playwright, ruff, pre-commit    |
| Infrastructure    | Docker Compose, Caddy, GitHub Actions, GHCR         |

## Roadmap

- [x] **Phase 0 - Design:** data model, state machine and architecture decisions
- [x] **Phase 1 - Skeleton:** Django project, Docker Compose, tests and CI
- [x] **Phase 2 - Data model:** models, constraints, indexes and migrations
- [x] **Phase 3 - Auth & isolation:** JWT, roles and Row-Level Security policies
- [x] **Phase 4 - Tickets API:** CRUD, state transitions, comments and event history
- [x] **Phase 5 - SLA engine:** business-time calculation, holidays and pauses
- [x] **Phase 6 - Background jobs:** SLA alerts, auto-close and email notifications with Celery
- [x] **Phase 7 - Demo data:** realistic seed data and demo accounts
- [x] **Phase 8 - Analytics:** SQL dashboard queries, indexes and query plans
- [x] **Phase 9 - Frontend:** ticket views and dashboard with Chart.js
- [x] **Phase 10 - Release:** production stack behind Caddy, published images, OpenAPI
  docs and browser tests (no public instance: see the status above)

## Getting started

This section is the quick start. Everything else about running and extending the
project (every environment variable, the database roles, migrations, working with data
under Row-Level Security, the API, the two kinds of tests, a checklist for new tables
and troubleshooting) is in the **[development guide](docs/development.md)**.

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) with Compose v2
- [uv](https://docs.astral.sh/uv/) (it installs the Python version in `.python-version`)
- GNU make. On Windows: `winget install ezwinports.make`

Every `make` target runs a single command, so without make you can copy it from the
[Makefile](Makefile).

Copy the example configuration first. Its values are for local development only;
set your own `JWT_SIGNING_KEY` (the file explains how to generate one):

```sh
cp .env.example .env
```

On first start, the database container creates two roles: `helpdesk_owner`, which owns
the tables and runs the migrations, and `helpdesk_app`, which the application uses and
which is always subject to Row-Level Security.

### Run the full stack in Docker

```sh
make up-app
```

This builds the production image and starts PostgreSQL, Redis, a one-off `migrate`
container and then the web server, the Celery worker and Celery beat. Migrations never
run automatically on web startup; the web, worker and beat services wait until `migrate`
has finished successfully.

Check that everything is up:

- <http://127.0.0.1:8000/health/live/>: the web process is running
- <http://127.0.0.1:8000/health/ready/>: the database and Redis are reachable

Stop it with `make down`. Data is kept in a named volume.

For a deployment, the same image runs behind Caddy with HTTPS from
`docker-compose.prod.yml`, with no default secrets and only Caddy exposed; on your own
machine it serves `https://localhost/`. See the [deployment guide](docs/deployment.md).

### Local development

Run Django and Celery on your machine against the database and Redis containers:

```sh
uv sync                      # create .venv with all dependencies
uv run pre-commit install    # run ruff before each commit
make up                      # start only PostgreSQL and Redis
make migrate                 # as helpdesk_owner
make seed                    # demo clients, accounts and ticket history (~2.5 min)
make run                     # http://127.0.0.1:8000 (Django admin at /admin/)
```

`make seed` prints the demo accounts when it finishes (see [Demo data](#demo-data)). To
start from an empty database instead, run `uv run backend/manage.py createsuperuser`.

If you need background tasks, start `make worker` and `make beat` in other terminals.
Do not run them while `make up-app` is running: two workers would share the queue and
two beat schedulers would send every periodic task twice.

### Common commands

| Command                 | Description                                              |
|-------------------------|----------------------------------------------------------|
| `make seed`             | Fill an empty database with demo data (`ARGS=--reset` to empty it first) |
| `make bench-db`         | Build the measurement database with 200,000 tickets      |
| `make bench-queries`    | Time the dashboard queries on it (`EXPLAIN ANALYZE`)     |
| `make test`             | Run the test suite against PostgreSQL (needs `make up`)  |
| `make e2e`              | Browser tests with Playwright (once: `uv run playwright install chromium`) |
| `make lint`             | Check linting and formatting with ruff, as CI does       |
| `make format`           | Apply ruff autofixes and format the code                 |
| `make migrations-check` | Fail if a model change has no migration                  |
| `make makemigrations`   | Create migrations for model changes                      |
| `make psql`             | Open a SQL console in the database container             |
| `make db-roles`         | Create or update the database roles (idempotent)         |
| `make ps` / `make logs` | Show container status / follow container logs            |
| `make down`             | Stop and remove all containers                           |

### Web interface

Open <http://127.0.0.1:8000/> and sign in with a [demo account](#demo-data):

| Page | Path | Who |
|---|---|---|
| Ticket list, with filters by status, priority and assignee | `/` | Everyone (clients see their company's tickets) |
| New ticket | `/tickets/new/` | Clients |
| Ticket: conversation, internal notes, history, transitions and triage | `/tickets/{id}/` | Everyone (internal notes and triage for staff only) |
| Dashboard with the six analytics charts | `/dashboard/` | Everyone (the client filter and agent workload for staff only) |

The pages are Django templates with no data in them: native JavaScript modules fill them
from the same JSON API, so the browser goes through the same permissions and Row-Level
Security as any other client. The access token lives only in memory and the refresh
token in an `HttpOnly`, `SameSite=Strict` cookie
([ADR-0006](docs/adr/0006-browser-tokens-refresh-cookie.md)). A strict Content Security
Policy allows no inline code, and nothing is ever inserted as HTML. The details are in
[Web interface](docs/frontend.md).

### API

A JSON API with JWT authentication: tickets, state transitions, triage, comments and
history. Clients see only their organization's tickets, and every status change goes
through the state machine. Endpoints, permissions by role, pagination and error codes are
in the [API reference](docs/api.md).

To try it from the browser, open <http://127.0.0.1:8000/api/docs/> (Swagger UI): sign in
with a [demo account](#demo-data) through `POST /api/auth/token/` on the page itself and
paste the `access` token in *Authorize*. The OpenAPI schema behind it is generated from
the code and checked against real responses in the test suite.

### Analytics

Six dashboard metrics, each one a SQL file run on the request's connection, so that
Row-Level Security isolates clients exactly as it does for the rest of the API:

- SLA compliance and response times (median and p90 in business minutes) per month and
  priority, with `GROUPING SETS` and `percentile_cont`
- Open ticket aging and the workload per agent (staff only), a snapshot of the work
  still to do
- Category trends with `lag()` and `rank()` over a complete grid of months
- The daily backlog, rebuilt from the append-only event history with a running sum

Each query is tested with exact results on hand-built data and cross-checked against
the ORM on the demo history. How they are built, and the measurements behind every
index kept, added or left out, are in [Analytics](docs/analytics.md).

### Background jobs

Celery runs the periodic jobs: every minute, a set of `INSERT ... SELECT ... ON CONFLICT
DO NOTHING` statements records the SLA warnings and breaches that have become due; every
hour, resolved tickets older than 7 days are closed through the state machine. Status
changes, alerts and public comments send emails, enqueued only after the transaction
commits. Schedules, idempotency and delivery guarantees are in
[Background jobs](docs/background-jobs.md).

### Demo data

Three fictitious client companies with support calendars in Madrid, Mexico City and
24x7, their SLA agreements, the support team, and six months of tickets up to now: a
mix of breached and met SLAs, pauses, reopenings and auto-closed tickets, generated
through the same services as real requests. Every account uses the password in
`DEMO_PASSWORD` (`demo1234` in development):

| Account | Role |
|---|---|
| `admin@soporte.example` | Admin (also Django admin) |
| `agente@soporte.example` | Agent |
| `cliente@alameda.example` | Client (Ferretería Alameda) |
| `cliente@pacifico.example` | Client (Transportes del Pacífico) |
| `cliente@vallebueno.example` | Client (Clínica Vallebueno) |

How the history is generated, the bulk mode for 200,000 tickets and why a reset never
reuses ids are in [Demo data](docs/demo-data.md).

## Documentation

- [Deployment](docs/deployment.md): the production stack behind Caddy, first start,
  updates and rollbacks, backups, rotating secrets and a real domain
- [Development guide](docs/development.md): configuration, database roles, working
  with Row-Level Security, tests, checklist for new tables, troubleshooting
- [API reference](docs/api.md): endpoints, permissions by role, pagination and errors
- [SLA and business time](docs/sla.md): what a business minute is, how deadlines are
  computed and how they move
- [Background jobs](docs/background-jobs.md): SLA alerts, auto-close and email
  notifications: schedules, idempotency and delivery guarantees
- [Demo data](docs/demo-data.md): demo accounts, the catalog, how the history is
  planned and written (through the services or in bulk), resetting and volume
- [Analytics](docs/analytics.md): how each dashboard query is built and tested, and
  the index review with its measurements
- [Web interface](docs/frontend.md): how the pages are built on the API, the browser
  session, security, the dashboard and how the pages are tested
- [Data model](docs/data-model.md): ER diagram, constraints, indexes and RLS policies
- [Ticket state machine](docs/state-machine.md): states, transitions and permissions
- Architecture decision records:
  - [ADR-0001](docs/adr/0001-multitenancy-shared-schema-rls.md): multi-tenancy with a shared schema and RLS
  - [ADR-0002](docs/adr/0002-sla-business-time-stored-due-dates.md): SLA in business time with stored due dates
  - [ADR-0003](docs/adr/0003-ticket-state-machine-service-layer.md): ticket state machine in the service layer
  - [ADR-0004](docs/adr/0004-rls-request-context.md): row-level security context per request (identify, then widen)
  - [ADR-0005](docs/adr/0005-synchronous-deadline-recalculation.md): deadlines recalculated synchronously when a calendar changes
  - [ADR-0006](docs/adr/0006-browser-tokens-refresh-cookie.md): browser tokens, the access token in memory and the refresh token in an HttpOnly cookie

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
