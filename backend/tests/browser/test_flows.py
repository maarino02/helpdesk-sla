"""The web interface in a real browser: the scripts run, not just their contracts.

apps/web/tests/test_pages.py checks what Django serves (URLs, labels, no inline
code); these tests click through the pages in Chromium, against a live server
under row-level security. Three flows that together run every page script:
a client opens a ticket; an agent handles it and the client sees only what a
client should; a session survives a reload, the dashboard draws, signing out
locks the pages again.

Locators are what a person reads (roles, labels, button names), so a control
without an accessible name fails here too. Run with make e2e; make test skips
them, since they need Chromium (uv run playwright install chromium).
"""

import re

import pytest
from playwright.sync_api import Page, expect

from apps.accounts.tests.factories import AgentUserFactory, ClientUserFactory
from apps.core.rls import system_context
from apps.sla.models import Priority
from apps.tickets.services.creation import create_ticket
from apps.tickets.tests.factories import CategoryFactory, default_policy

pytestmark = pytest.mark.e2e

TITLE = "La VPN se desconecta al cambiar de red"


@pytest.fixture
def world():
    """A client, an agent and a category, committed before the browser starts."""
    with system_context():
        for priority in Priority:  # Creating a ticket needs its SLA policy.
            default_policy(priority)
        return {
            "client": ClientUserFactory(full_name="Javier Moreno"),
            "agent": AgentUserFactory(full_name="Laura Gil"),
            "category": CategoryFactory(name="Red y VPN"),
        }


@pytest.fixture
def ticket(world):
    """A new ticket of the client, opened through the service like the API does."""
    with system_context():
        return create_ticket(
            requester=world["client"],
            title=TITLE,
            description="Cada vez que paso del wifi al cable.",
            category=world["category"],
            priority=Priority.HIGH,
        )


def badges(page: Page):
    return page.locator("[data-badges]")


def comments(page: Page):
    return page.locator("[data-comments]")


def test_a_client_opens_a_ticket(page: Page, sign_in, world):
    sign_in(world["client"])

    page.get_by_role("main").get_by_role("link", name="Nuevo ticket").click()
    page.get_by_label("Título").fill(TITLE)
    page.get_by_label("Descripción").fill("Cada vez que paso del wifi al cable.")
    page.get_by_label("Categoría").select_option(label="Red y VPN")
    page.get_by_label("Prioridad").select_option(label="Alta")
    page.get_by_role("button", name="Crear ticket").click()

    # The ticket page, with what the services set: the number and the status.
    expect(page).to_have_url(re.compile(r"/tickets/\d+/$"))
    slug = world["client"].organization.slug.upper()
    expect(page.locator("[data-field=reference]")).to_have_text(f"{slug}-1")
    expect(page.locator("[data-field=title]")).to_have_text(TITLE)
    expect(badges(page).get_by_text("Nuevo", exact=True)).to_be_visible()
    expect(badges(page).get_by_text("Alta", exact=True)).to_be_visible()
    # A client cannot move a new ticket: no status buttons, and no triage.
    expect(page.get_by_text("No hay cambios de estado disponibles.")).to_be_visible()
    expect(page.get_by_role("heading", name="Triaje")).to_be_hidden()


def test_an_agent_handles_it_and_the_client_sees_only_the_public_part(
    page: Page, sign_in, sign_out, live_server, world, ticket
):
    agent, client = world["agent"], world["client"]
    sign_in(agent)

    # The list, filtered as an agent would: the new ticket, from another page.
    page.get_by_label("Estado").select_option(label="Nuevo")
    expect(page).to_have_url(re.compile(r"status=new"))
    page.get_by_role("link", name=ticket.reference).click()
    expect(page.locator("[data-field=title]")).to_have_text(TITLE)

    # Triage: assign it to herself.
    page.get_by_label("Asignado").select_option(label=agent.full_name)
    page.get_by_role("button", name="Guardar cambios").click()
    expect(page.locator("[data-facts]")).to_contain_text(agent.full_name)

    # The state machine offers "Atender" for new -> open to staff.
    page.get_by_role("button", name="Atender").click()
    expect(badges(page).get_by_text("Abierto", exact=True)).to_be_visible()

    # A public comment and an internal note.
    page.get_by_label("Añadir un comentario").fill("Lo estoy mirando.")
    page.get_by_role("button", name="Enviar").click()
    expect(comments(page)).to_contain_text("Lo estoy mirando.")
    page.get_by_label("Añadir un comentario").fill("Parece el cambio de ayer en el servidor.")
    page.get_by_label("Nota interna (el cliente no la ve)").check()
    page.get_by_role("button", name="Enviar").click()
    expect(comments(page)).to_contain_text("Parece el cambio de ayer en el servidor.")

    sign_out()
    sign_in(client)
    page.goto(f"{live_server.url}/tickets/{ticket.pk}/")

    expect(badges(page).get_by_text("Abierto", exact=True)).to_be_visible()
    expect(comments(page)).to_contain_text("Lo estoy mirando.")
    # Row-level security and the API both hide it; the page shows what it gets.
    expect(comments(page)).not_to_contain_text("Parece el cambio de ayer")
    expect(page.get_by_label("Nota interna (el cliente no la ve)")).to_be_hidden()
    expect(page.get_by_role("heading", name="Triaje")).to_be_hidden()


def test_the_session_survives_a_reload_and_signing_out_locks_the_pages(
    page: Page, sign_in, sign_out, live_server, world, ticket
):
    agent = world["agent"]
    sign_in(agent)

    # The access token lives only in memory: after a reload the page gets a new
    # one with the refresh cookie (ADR-0006) instead of going to the login page.
    page.reload()
    expect(page.get_by_role("heading", name="Tickets")).to_be_visible()
    expect(page.get_by_role("banner").get_by_text(agent.full_name)).to_be_visible()

    # The dashboard: every chart for staff, each drawn or with its "no data"
    # message, none with an error.
    page.get_by_role("link", name="Panel").click()
    expect(page.get_by_role("heading", name="Panel")).to_be_visible()
    cards = page.locator("[data-chart]")
    expect(cards).to_have_count(6)
    page.wait_for_function(
        """() => [...document.querySelectorAll("[data-chart]")].every((card) =>
            Chart.getChart(card.querySelector("canvas")) ||
            !card.querySelector("[data-message]").hidden)"""
    )
    expect(page.locator("[data-chart] [data-message].error")).to_have_count(0)
    drawn = page.evaluate(
        """() => [...document.querySelectorAll("[data-chart]")]
            .filter((card) => Chart.getChart(card.querySelector("canvas")))
            .map((card) => card.dataset.chart)"""
    )
    # With one open ticket these four have something to draw.
    assert {"daily-backlog", "open-ticket-aging", "category-trends", "agent-workload"} <= set(
        drawn
    ), drawn

    sign_out()
    # The cookie is gone: a page that needs a session sends back to the login.
    page.goto(f"{live_server.url}/dashboard/")
    expect(page).to_have_url(re.compile(r"/login/\?next=%2Fdashboard%2F"))
    expect(page.get_by_role("heading", name="Iniciar sesión")).to_be_visible()
