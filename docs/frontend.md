# Web interface

The browser side of HelpDesk SLA: a ticket list, a form to open tickets, a ticket page
with the conversation and the allowed transitions, and a dashboard with the analytics
charts. The [README](../README.md#screenshots) has screenshots. How the browser keeps a
session is decided in [ADR-0006](adr/0006-browser-tokens-refresh-cookie.md); where the
files are and how to work on them is in the
[development guide](development.md#web-pages).

## Contents

- [How it is built](#how-it-is-built)
- [Pages](#pages)
- [Signing in and staying signed in](#signing-in-and-staying-signed-in)
- [Roles in the interface](#roles-in-the-interface)
- [Security in the browser](#security-in-the-browser)
- [Static files and modules](#static-files-and-modules)
- [The dashboard](#the-dashboard)
- [How it is tested](#how-it-is-tested)
- [Limitations](#limitations)

## How it is built

Each page is a Django template with no data in it: it lays out the screen and loads one
JavaScript module, which asks the JSON API for the data and fills the page. The page
views ([`apps/web/urls.py`](../backend/apps/web/urls.py)) never touch the database.

So the browser is one more API client. It sends the same requests, with the same token,
as a script would, and goes through the same permissions, the same Row-Level Security
context and the same services. No business rule is written twice: the JavaScript does
not know the state machine or how an SLA state is worked out, it shows what the API
returns (see [Roles in the interface](#roles-in-the-interface)).

The JavaScript is plain ES modules, loaded by the browser as they are: no Node, no
bundler and no build step. The project stays a Python project, and what runs in the
browser is the file in the repository.

Alternatives considered:

- **Django templates that render the data on the server.** Simpler pages and no
  JavaScript for reading, but a second way into the data, with session authentication,
  its own permission checks and its own RLS context to get right. Every rule would have
  to hold in two places.
- **A single-page application with a framework (React, Vue).** The usual choice for a
  richer interface, but it brings Node, a bundler and a build step to a project with
  five screens, and a second toolchain to keep up to date.

## Pages

| Page | Path | Module | API calls | Who |
|---|---|---|---|---|
| Login | `/login/` | `login.js` | `POST /api/auth/session/`, `POST /api/auth/session/refresh/` | Everyone |
| Ticket list | `/` | `tickets.js` | `GET /api/tickets/` with filters and cursor; `GET /api/staff/` for the assignee filter | Everyone; staff also see client and assignee |
| New ticket | `/tickets/new/` | `ticket_new.js` | `GET /api/categories/`, `POST /api/tickets/` | Clients |
| Ticket | `/tickets/{id}/` | `ticket.js` | `GET /api/tickets/{id}/` with every page of `comments/` and `events/`; `POST .../transitions/`, `POST .../comments/`, `PATCH /api/tickets/{id}/`; `GET /api/staff/` and `GET /api/categories/` for triage | Everyone; triage and internal notes for staff |
| Dashboard | `/dashboard/` | `dashboard.js` | The six `GET /api/analytics/...` endpoints; `GET /api/organizations/` for the client filter | Everyone; client filter and agent workload for staff |

Every page with a session also calls `GET /api/me/` when it starts
([`layout.js`](../backend/apps/web/static/web/js/layout.js)), and the header's logout
button calls `POST /api/auth/session/logout/`. The endpoints are described in the
[API reference](api.md).

A few behaviours shared by the pages:

- **Filters live in the URL** (`history.replaceState`) in the list and the dashboard:
  reloading, going back or sharing the link keeps them.
- **Stale answers are dropped.** Each load gets a number, and an answer for an older one
  is ignored. Without it, a slow answer to the previous filters could arrive last and
  overwrite the current ones.
- **The ticket page reads everything again after any change.** A comment can move the
  ticket (a first response opens it, a client reply resumes it), so patching the page
  by hand would have to repeat the server's rules. A `409` also reloads it: someone else
  changed the ticket, and the page should show what the message talks about.

## Signing in and staying signed in

The access token (15 minutes) lives only in a variable of
[`api.js`](../backend/apps/web/static/web/js/api.js); the refresh token (one day) lives
in an `HttpOnly`, `SameSite=Strict` cookie that only the three `/api/auth/session/`
endpoints receive. Scripts can read neither the cookie nor, after a reload, the old
access token.

```mermaid
sequenceDiagram
    participant P as Page
    participant A as api.js
    participant S as /api/auth/session/
    participant API as API endpoint

    P->>A: api("/api/tickets/")
    Note over A: no access token (page just loaded)
    A->>S: POST refresh/ (cookie sent by the browser)
    S-->>A: 200 {access}
    A->>API: GET with Authorization: Bearer
    API-->>A: 200 data
    A-->>P: data
    Note over A: 15 minutes later
    A->>API: GET with the old token
    API-->>A: 401
    A->>S: POST refresh/
    S-->>A: 200 {access}
    A->>API: GET again, once
    API-->>A: 200 data
```

- Every request goes through `api()`. Without a token, or after a `401`, it asks for a
  new one once and repeats the request once. If the refresh answers `401` there is no
  session (no cookie, expired, or the user was deactivated), and it goes to the login
  page with `?next=` pointing back.
- Requests that get a `401` at the same time share one refresh instead of each asking
  for its own.
- `goToLogin()` returns a promise that never settles: the page is going away, and
  nothing after it must run with no data.
- The login page first tries a refresh. While the cookie is valid, opening `/login/`
  goes straight back in.
- Tabs share the cookie, so a new tab is already signed in, with its own access token.

Why not the access token in `localStorage`, or a Django session cookie, is in
[ADR-0006](adr/0006-browser-tokens-refresh-cookie.md), along with how the session
endpoints resist CSRF.

## Roles in the interface

What a user may do is decided by the API; the pages only decide what to show.

- Elements meant for some roles carry `data-roles="agent admin"`, and `layout.js` shows
  them only to those roles once `/api/me/` answers. A client who unhides the triage form
  in the developer tools gets a `403` from the API.
- The transition buttons come from `allowed_transitions` in the ticket's detail, worked
  out by the state machine for that ticket and that user. The page only knows the
  button text for each pair (`TRANSITION_LABELS` in `ticket.js`).
- The SLA badges come from `sla_state` in each ticket. The rules (paused in `pending`,
  a late first response counts as breached, and so on) are in
  [SLA and business time](sla.md), in one place.
- Pages with a session start as `<main hidden>` and are shown once the user is known, so
  nothing appears before the session is checked or for the wrong role.

## Security in the browser

A script injected into the page could use the session while the page is open (ADR-0006
accepts this), so the pages are built so that no script but the site's own runs:

- **Content-Security-Policy** on every response (`CONTENT_SECURITY_POLICY` in
  `config/settings/base.py`, set by a middleware in
  [`apps/core/middleware.py`](../backend/apps/core/middleware.py)): scripts, styles,
  images and connections only from the site itself, no `unsafe-inline`, no plugins,
  and the site may not be framed. The pages have no inline `<script>`, no `style="..."`
  and no `onclick`. The middleware goes before WhiteNoise, which answers static files
  without calling the middleware after it.
- **Data is inserted as text.** [`dom.js`](../backend/apps/web/static/web/js/dom.js)
  builds elements with `textContent`; no script uses `innerHTML` or any other way of
  parsing HTML. A ticket titled `<img src=x onerror=...>` shows those characters.
- **No open redirect after login.** `next` is followed only when it is a path of this
  site: `//evil.example/` and `https://evil.example/` are refused.
- **Forms are `method="post"`.** If the script fails to load, submitting the login form
  does not put the password in the URL, where it would stay in the history and the
  server logs.

## Static files and modules

In production, `collectstatic` copies each file with a hash of its content in the name
(`api.js` becomes `api.1f2e3d4a5b6c.js`) and WhiteNoise serves them with a long cache
lifetime: a changed file gets a new name, so browsers never use an old copy.

The templates link the hashed names, but a module that imports `./api.js` would still
load the unhashed, cacheable file. The storage in
[`apps/core/storage.py`](../backend/apps/core/storage.py) turns on Django's rewriting of
those imports too. It only recognises relative paths in statements ending with `;`, so
every import in the project has that form, and a test checks it.

[`labels.js`](../backend/apps/web/static/web/js/labels.js) holds the Spanish text for
the API's codes (statuses, priorities, SLA states), and dates are formatted with `Intl`
in the browser's time zone.

## The dashboard

Six charts, one per analytics endpoint ([Analytics](analytics.md)), drawn with
Chart.js.

- **Chart.js 4.6.1 is copied into the repository**
  (`static/web/vendor/chart.js-4.6.1/`, with its licence), not loaded from a CDN. The
  CSP allows only the site's own scripts, and a copy cannot change under the site. The
  files were checked against the package published on npm (`sha512`). The source map is
  kept: the
  production storage rewrites the `sourceMappingURL` comment and fails if the map is
  missing. pre-commit leaves the folder alone, so the files stay byte for byte.
- It is loaded as a classic deferred script before the page's module, which runs after
  it and finds `window.Chart`. Chart.js draws on a `<canvas>` and sets styles through
  the CSSOM, which the CSP allows.
- **Each chart loads on its own**, in parallel (`Promise.allSettled`): one metric that
  fails shows a message in its card and leaves the others drawn.
- The period and the client filter live in the URL. The open ticket aging is a
  snapshot of now and ignores the period.
- The series colours are CSS variables (`--chart-1` to `--chart-8` in `base.css`), read
  with `getComputedStyle`, so the palette is defined once with the rest of the styles.
- Clients see their own organization's metrics, without the client filter and without
  the agent workload chart.

## How it is tested

Two layers. Django tests check the **contract between the scripts and Django**, where a
change on one side silently breaks the other; browser tests run the scripts.

- [`apps/web/tests/test_pages.py`](../backend/apps/web/tests/test_pages.py):
  - every page renders without a database, with the CSP header and no inline code;
  - each page loads one module that exists, plus Chart.js on the dashboard only;
  - the URLs written in the scripts are the ones Django resolves, for the pages and for
    every API endpoint, including each analytics metric (a new metric fails the test
    until the dashboard shows it);
  - the labels in `labels.js` match the model `choices` (code, order and text);
  - every transition of the state machine has a button text, and every event type a
    description in the history;
  - no script writes HTML, every import has the form `collectstatic` rewrites, and a
    real `collectstatic` hashes the modules and the imports between them;
  - forms post, and pages with a session start hidden.
- [`apps/core/tests/test_csp.py`](../backend/apps/core/tests/test_csp.py): the policy,
  its place before WhiteNoise, the header on API responses and static files, and the
  Django admin still working under it.
- The API the pages use (`allowed_transitions`, `sla_state`, `/api/staff/`, the session
  endpoints) has its own tests, like any other endpoint.

**In a real browser**, [`tests/browser/`](../backend/tests/browser/) drives Chromium with
Playwright against pytest-django's live server, as `helpdesk_app` and with real
commits, so the pages go through row-level security as in production. Three flows run
every page script:

1. A client opens a ticket: the form, the redirect to the new ticket, its number and
   status, no status buttons and no triage for a client.
2. An agent filters the list, opens the ticket, assigns it, moves it to open, writes a
   public comment and an internal note; the client then sees the status and the
   comment, but not the note.
3. A reload keeps the session (a new access token from the refresh cookie), the
   dashboard settles every chart with no error, and signing out sends a protected page
   back to the login.

Every test also fails on any console error, uncaught exception or Content-Security-Policy
violation, so a broken script cannot pass by leaving a flow looking complete. Locators
are what a person reads (roles, labels, button names), which also checks that every
control has an accessible name. Breaking the scripts on purpose (a button text, the
token refresh, an exception while drawing, an inline style set from a script) fails
them.

`make test` skips them, since they need Chromium; `make e2e` runs them, and so does a
CI job, which keeps a Playwright trace of any failure (screenshots, network and console
of every step) and must pass before an image is published.

## Limitations

- **Three browser flows, one browser.** They cover the main paths in Chromium only;
  less common ones (the "Cargar más" pagination, a 409 after a concurrent change, the
  custom period of the dashboard) are covered at the API, not in the browser.
- **No live updates.** A page shows the ticket as it was when it loaded or last
  changed. A conflicting change by someone else is noticed on the next action, as a
  `409`, and the page reloads.
- **Spanish only.** The interface text is in the templates and scripts, with no
  translation layer.
- **Accessibility not audited.** The pages use labels, landmarks and text alternatives
  for the charts, but no audit has been done with a screen reader.
