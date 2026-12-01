"""Fixtures for the browser tests: a live server under row-level security, a
Chromium page that fails the test on any console error, and signing in.

The server is pytest-django's live_server: Django in a thread of this process,
on the test database, serving the static files as they are in the repository.
With production_like (tests/conftest.py) every request commits for real and
runs as helpdesk_app, so the pages go through row-level security as in
production. Data is created with system_context(), before the browser acts.
"""

import re

import pytest
from playwright.sync_api import Page, expect

PASSWORD = "password"  # The user factories' password.

# Expected failed requests, which Chrome logs as console errors: the login page
# first tries to resume a session with the refresh cookie, and without one the
# answer is a 401 by design (ADR-0006).
EXPECTED_ERRORS = [re.compile(r"status of 401 .*/api/auth/session/refresh/")]


@pytest.fixture(autouse=True, scope="package")
def _allow_orm_next_to_playwright():
    """Playwright's sync API keeps an event loop running in this thread, and
    Django then refuses database calls from it (SynchronousOnlyOperation),
    although nothing runs concurrently: data is created before the browser acts,
    and the live server answers from its own thread.

    For this package only, and from its first test to its last: the browser is a
    session fixture, so the loop already runs when the database fixtures of each
    test set up and tear down.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
        yield


@pytest.fixture(autouse=True)
def _browser_test(production_like, live_server):
    """Every test here: real commits as helpdesk_app, and the live server."""


@pytest.fixture
def page(page: Page):
    """pytest-playwright's page, failing the test on any error the user would not see.

    Console errors, uncaught exceptions and Content-Security-Policy violations,
    which the browser reports as console errors: a broken script can leave a
    flow looking complete. The violation listener makes each one a single,
    explicit line.
    """
    problems = []

    def on_console(message):
        if message.type != "error":
            return
        text = f"{message.text} at {message.location.get('url')}"
        if not any(pattern.search(text) for pattern in EXPECTED_ERRORS):
            problems.append(f"console: {text}")

    page.on("console", on_console)
    page.on("pageerror", lambda error: problems.append(f"exception: {error}"))
    page.add_init_script(
        """document.addEventListener("securitypolicyviolation", (event) =>
            console.error(`CSP violation: ${event.violatedDirective} ${event.blockedURI}`));"""
    )
    yield page
    assert problems == []


@pytest.fixture
def sign_in(page: Page, live_server):
    """Sign in through the login page, as a person would, and wait for the list."""

    def sign_in(user):
        page.goto(f"{live_server.url}/login/")
        page.get_by_label("Email").fill(user.email)
        page.get_by_label("Contraseña").fill(PASSWORD)
        page.get_by_role("button", name="Entrar").click()
        expect(page.get_by_role("heading", name="Tickets")).to_be_visible()
        # In the header: staff also see names in the assignee filter.
        expect(page.get_by_role("banner").get_by_text(user.full_name)).to_be_visible()

    return sign_in


@pytest.fixture
def sign_out(page: Page):
    def sign_out():
        page.get_by_role("button", name="Cerrar sesión").click()
        expect(page.get_by_role("heading", name="Iniciar sesión")).to_be_visible()

    return sign_out
