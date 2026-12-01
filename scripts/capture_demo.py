"""The README's screenshots and demo GIF, taken from the running application.

    make run                                  (in another terminal, on demo data)
    uv run python scripts/capture_demo.py     [--base-url http://127.0.0.1:8000]

Needs Chromium (uv run playwright install chromium) and Docker, which runs ffmpeg
to turn the recording into a GIF. Writes docs/images/: tickets.png, new-ticket.png,
ticket.png, ticket-client.png, dashboard.png and demo.gif.

It acts through the pages like a person, so it changes the data: each run opens a
ticket as the demo client, and the demo agent assigns, opens and answers it. Use it
on demo data (make seed), never on data that matters. The password is
DEMO_PASSWORD, as in make seed (demo1234 in development).

Two passes over the same ticket:
- the recording, 1280x800 at normal scale, slowed down so it can be followed;
- the screenshots, 1280 px wide at scale 1.25: 1600 px images drawn at that size
  by the browser instead of resized afterwards.
Before the list's screenshot it checks that the table fits 1280 px without a
horizontal scroll, the width the layout was tuned for.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
FFMPEG = "mwader/static-ffmpeg:7.1"

WIDTH = 1280
SCALE = 1.25  # 1280 CSS pixels -> 1600 image pixels.

CLIENT = "cliente@alameda.example"
AGENT = "agente@soporte.example"
ADMIN = "admin@soporte.example"

TITLE = "La VPN se desconecta al cambiar de red"
DESCRIPTION = (
    "Desde ayer, cada vez que el portátil pasa del wifi de la oficina al cable, la VPN "
    "se cae y tengo que volver a iniciar sesión. Me pasa varias veces al día."
)
CATEGORY = "Red y VPN"
PRIORITY = "Alta"
PERIOD = "Últimos 6 meses"
REPLY = "Hola, Javier. Lo estamos mirando: te escribo en cuanto sepa algo."
NOTE = "Coincide con el cambio de ayer en el concentrador de VPN. Reviso la configuración."


def sign_in(page: Page, base_url, email, password, *, slowly=False):
    page.goto(f"{base_url}/login/")
    fill(page.get_by_label("Email"), email, slowly)
    fill(page.get_by_label("Contraseña"), password, slowly)
    page.get_by_role("button", name="Entrar").click()
    expect(page.get_by_role("heading", name="Tickets")).to_be_visible()
    expect(page.locator("#ticket-rows tr").first).to_be_visible()


def sign_out(page: Page):
    page.get_by_role("button", name="Cerrar sesión").click()
    expect(page.get_by_role("heading", name="Iniciar sesión")).to_be_visible()


def fill(field, text, slowly):
    # Typed key by key in the recording, so it reads as someone typing.
    if slowly:
        field.press_sequentially(text, delay=25)
    else:
        field.fill(text)


def fill_ticket_form(page: Page, *, slowly=False):
    fill(page.get_by_label("Título"), TITLE, slowly)
    fill(page.get_by_label("Descripción"), DESCRIPTION, slowly)
    page.get_by_label("Categoría").select_option(label=CATEGORY)
    page.get_by_label("Prioridad").select_option(label=PRIORITY)


def open_ticket(page: Page, url):
    page.goto(url)
    expect(page.locator("[data-loaded]")).to_be_visible()


def charts_settled(page: Page):
    """Every chart drawn or showing its message, as in the browser tests, and
    done animating: Chart.js grows each chart from zero for about a second, and
    a screenshot taken meanwhile shows every value smaller than it is."""
    page.wait_for_function(
        """() => [...document.querySelectorAll("[data-chart]")]
            .filter((card) => !card.hidden)
            .every((card) => {
                const chart = Chart.getChart(card.querySelector("canvas"));
                return chart ? !Chart.animator.running(chart)
                             : !card.querySelector("[data-message]").hidden;
            })"""
    )


def record(browser, base_url, password, folder) -> tuple[str, Path]:
    """The demo: a client opens a ticket, the agent takes it, the dashboard."""
    size = {"width": WIDTH, "height": 800}
    context = browser.new_context(viewport=size, record_video_dir=folder, record_video_size=size)
    page = context.new_page()

    def pause(seconds=1.5):
        # A recording, not a test: time for whoever watches to read the screen.
        page.wait_for_timeout(seconds * 1000)

    sign_in(page, base_url, CLIENT, password, slowly=True)
    pause()
    page.get_by_role("main").get_by_role("link", name="Nuevo ticket").click()
    fill_ticket_form(page, slowly=True)
    pause()
    page.get_by_role("button", name="Crear ticket").click()
    expect(page.locator("[data-loaded]")).to_be_visible()
    ticket_url = page.url
    reference = page.locator("[data-field=reference]").inner_text()
    pause(2.5)

    sign_out(page)
    sign_in(page, base_url, AGENT, password, slowly=True)
    page.get_by_label("Estado").select_option(label="Nuevo")
    pause()
    page.get_by_role("link", name=reference).click()
    expect(page.locator("[data-loaded]")).to_be_visible()
    pause()
    page.get_by_label("Asignado").select_option(label="Laura Gil")
    page.get_by_role("button", name="Guardar cambios").click()
    pause()
    page.get_by_role("button", name="Atender").click()
    expect(page.locator("[data-badges]").get_by_text("Abierto", exact=True)).to_be_visible()
    pause()
    fill(page.get_by_label("Añadir un comentario"), REPLY, True)
    page.get_by_role("button", name="Enviar").click()
    expect(page.locator("[data-comments]")).to_contain_text(REPLY)
    fill(page.get_by_label("Añadir un comentario"), NOTE, True)
    page.get_by_label("Nota interna (el cliente no la ve)").check()
    page.get_by_role("button", name="Enviar").click()
    expect(page.locator("[data-comments]")).to_contain_text(NOTE)
    pause(2.5)

    page.get_by_role("link", name="Panel").click()
    charts_settled(page)
    # The demo history covers about six months: the default twelve leave half empty.
    page.get_by_label("Periodo").select_option(label=PERIOD)
    charts_settled(page)
    pause()
    page.mouse.wheel(0, 700)
    pause(3)

    video = Path(page.video.path())
    context.close()  # Writes the video.
    return ticket_url, video


def screenshots(browser, base_url, password, ticket_url):
    context = browser.new_context(
        viewport={"width": WIDTH, "height": 900}, device_scale_factor=SCALE
    )
    page = context.new_page()

    def shot(name):
        page.screenshot(path=IMAGES / name, full_page=True)
        print(f"docs/images/{name}")

    sign_in(page, base_url, CLIENT, password)
    page.goto(f"{base_url}/tickets/new/")
    fill_ticket_form(page)
    page.evaluate("document.activeElement.blur()")  # No focus ring in the picture.
    shot("new-ticket.png")
    open_ticket(page, ticket_url)
    shot("ticket-client.png")
    sign_out(page)

    sign_in(page, base_url, AGENT, password)
    page.get_by_label("Estado").select_option(label="Abierto")
    expect(page.locator("#ticket-rows tr").first).to_be_visible()
    fits = page.evaluate(
        """() => document.querySelector("table.tickets").getBoundingClientRect().right
                 <= document.documentElement.clientWidth"""
    )
    if not fits:
        sys.exit(f"The ticket list is wider than {WIDTH} px: a column would be cut off.")
    shot("tickets.png")
    open_ticket(page, ticket_url)
    shot("ticket.png")
    sign_out(page)

    sign_in(page, base_url, ADMIN, password)
    page.goto(f"{base_url}/dashboard/")
    page.get_by_label("Periodo").select_option(label=PERIOD)
    charts_settled(page)
    shot("dashboard.png")
    context.close()


def to_gif(video: Path):
    """WebM to GIF with ffmpeg in a throwaway container: a palette made from the
    clip itself (better colours than the web palette), 10 frames a second, 960 px."""
    graph = (
        "fps=10,scale=960:-1:flags=lanczos,split[a][b];"
        "[a]palettegen=max_colors=128:stats_mode=diff[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    )
    subprocess.run(
        ["docker", "run", "--rm", "-v", f"{video.parent}:/in", "-v", f"{IMAGES}:/out", FFMPEG]
        + ["-y", "-loglevel", "error", "-i", f"/in/{video.name}", "-vf", graph]
        + ["-loop", "0", "/out/demo.gif"],
        check=True,
    )
    size = (IMAGES / "demo.gif").stat().st_size / 1_000_000
    print(f"docs/images/demo.gif ({size:.1f} MB)")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    password = os.environ.get("DEMO_PASSWORD", "demo1234")

    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        # Slowed down for the recording only.
        slow = playwright.chromium.launch(slow_mo=150)
        ticket_url, video = record(slow, base_url, password, folder)
        slow.close()
        fast = playwright.chromium.launch()
        screenshots(fast, base_url, password, ticket_url)
        fast.close()
        to_gif(video)


if __name__ == "__main__":
    main()
