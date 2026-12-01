"""The OpenAPI schema (/api/schema/, Swagger UI at /api/docs/) against the API itself.

A schema generated without warnings can still be wrong without anyone noticing:
a view that reads one serializer and answers with another is described with
the wrong one, and filters read by hand are left out. So, besides generating it
without warnings, these tests check it against what the API does:

- every /api/ route is in it;
- real responses, success and error, validate against the schema of their
  status code, and successful ones have no field the schema does not list;
- the rows of each metric are exactly the columns of its SQL query.

As in the other API tests, force_authenticate keeps the test's system context.
"""

import copy
import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest
from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.db import connection
from django.urls import resolve, reverse
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from jsonschema import Draft202012Validator
from rest_framework.test import APIClient

from apps.accounts.tests.factories import AgentUserFactory, ClientUserFactory
from apps.analytics.period import Period
from apps.analytics.queries import load
from apps.core.tests.html import inline_code
from apps.sla.models import Priority
from apps.tickets.tests.factories import CategoryFactory, default_policy
from apps.web.api_docs import docs_policy
from tests.test_api_views import api_routes

pytestmark = pytest.mark.django_db

PASSWORD = "password"  # The user factories' password.


@pytest.fixture(scope="module")
def schema():
    return SchemaGenerator().get_schema(request=None, public=True)


def test_the_schema_has_no_warnings(tmp_path):
    # --fail-on-warn: a view the generator cannot describe fails here, with the
    # generator's message, instead of being published as a guess.
    call_command("spectacular", "--validate", "--fail-on-warn", "--file", tmp_path / "schema.yml")


def test_every_api_route_is_in_the_schema(schema):
    # api_routes writes <int:pk> as {id}, as the schema does.
    documentation = {"/api/schema/", "/api/docs/"}

    assert set(api_routes()) - documentation == set(schema["paths"])


# --- The documentation pages -------------------------------------------------


def test_the_schema_and_the_docs_need_no_token():
    api = APIClient()
    # Not even a stale one, as Swagger UI may send after the token expires.
    api.credentials(HTTP_AUTHORIZATION="Bearer expired")

    assert api.get(reverse("api-schema")).status_code == 200
    assert api.get(reverse("api-docs")).status_code == 200


def test_the_docs_page_works_under_the_content_security_policy(client, settings):
    response = client.get(reverse("api-docs"))
    html = response.content.decode()

    assert response.status_code == 200
    # The site's policy, plus data: images (two icons of Swagger UI's stylesheet).
    policy = response["Content-Security-Policy"].split("; ")
    site = settings.CONTENT_SECURITY_POLICY.split("; ")
    assert [d for d in policy if d not in site] == ["img-src 'self' data:"]
    assert [d for d in site if d not in policy] == ["img-src 'self'"]
    assert inline_code(html) == ([], [])
    # Swagger UI from this site's static files, not a CDN.
    static = re.findall(r'(?:src|href)="/static/([^"]+)"', html)
    assert static and all(finders.find(path) for path in static), static
    assert "//" not in "".join(re.findall(r'(?:src|href)="([^"]+)"', html))
    # The start-up code the template would have put inline, served as a script.
    [script] = re.findall(r'<script src="(/api/docs/\?script=)"', html)
    start = client.get(script)
    assert start.status_code == 200
    assert start["Content-Type"].startswith("application/javascript")
    assert "SwaggerUIBundle" in start.content.decode()


def test_the_docs_policy_fails_closed():
    # If the site's policy loses its img-src 'self', the page must not go out
    # with a policy built from nothing.
    with pytest.raises(ValueError):
        docs_policy("default-src 'self'; script-src 'self'")


# --- Responses against the schema --------------------------------------------


def json_schema(node, strict):
    """OpenAPI 3.0 to JSON Schema: nullable becomes a null alternative, and in
    strict mode an object rejects properties it does not list."""
    if isinstance(node, list):
        return [json_schema(item, strict) for item in node]
    if not isinstance(node, dict):
        return node
    node = {key: json_schema(value, strict) for key, value in node.items()}
    if strict and "properties" in node:
        node.setdefault("additionalProperties", False)
    if node.pop("nullable", False):
        return {"anyOf": [node, {"type": "null"}]}
    return node


def check(schema, response, method, path):
    """The response validates against the schema of its path, method and status."""
    operation = schema["paths"][path][method]
    documented = operation["responses"].get(str(response.status_code))
    assert documented, f"{method.upper()} {path}: {response.status_code} is not documented"
    if "content" not in documented:
        assert not response.content, "a body the schema does not describe"
        return
    body_schema = documented["content"]["application/json"]["schema"]
    # Strict only for successes: error bodies may add fields (a 409 adds the
    # current status), which the Error schema leaves open.
    strict = response.status_code < 400
    validator = Draft202012Validator(
        {
            **json_schema(copy.deepcopy(body_schema), strict),
            "components": json_schema(copy.deepcopy(schema["components"]), strict),
        }
    )
    body = response.json()
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(body)]
    assert not errors, f"{method.upper()} {path} {response.status_code}: {errors}"


def api_as(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


@pytest.fixture
def people():
    client = ClientUserFactory()
    agent = AgentUserFactory()
    for priority in Priority:  # Creating a ticket needs its SLA policy.
        default_policy(priority)
    return client, agent


def test_ticket_responses_match_the_schema(schema, people):
    client, agent = people
    category = CategoryFactory()
    as_client, as_agent = api_as(client), api_as(agent)

    created = as_client.post(
        reverse("tickets:list"),
        {
            "title": "No arranca",
            "description": "Pantalla negra.",
            "category": category.pk,
            "priority": "high",
        },
        format="json",
    )
    check(schema, created, "post", "/api/tickets/")
    ticket = created.json()["id"]
    detail = f"/api/tickets/{ticket}/"

    calls = [
        (as_agent.get(reverse("tickets:list"), {"status": "new"}), "get", "/api/tickets/"),
        (as_agent.get(reverse("tickets:list"), {"status": "nope"}), "get", "/api/tickets/"),
        (as_agent.get(detail), "get", "/api/tickets/{id}/"),
        (
            as_agent.patch(detail, {"assignee": agent.pk, "priority": "critical"}, format="json"),
            "patch",
            "/api/tickets/{id}/",
        ),
        (
            as_client.patch(detail, {"priority": "low"}, format="json"),
            "patch",
            "/api/tickets/{id}/",
        ),
        # 403: the transition exists, not for a client; 409: not from "new".
        (
            as_client.post(f"{detail}transitions/", {"to_status": "open"}, format="json"),
            "post",
            "/api/tickets/{id}/transitions/",
        ),
        (
            as_agent.post(f"{detail}transitions/", {"to_status": "closed"}, format="json"),
            "post",
            "/api/tickets/{id}/transitions/",
        ),
        (
            as_agent.post(f"{detail}transitions/", {"to_status": "open"}, format="json"),
            "post",
            "/api/tickets/{id}/transitions/",
        ),
        (
            as_agent.post(
                f"{detail}comments/", {"body": "Lo miro.", "is_internal": True}, format="json"
            ),
            "post",
            "/api/tickets/{id}/comments/",
        ),
        (
            as_client.post(
                f"{detail}comments/", {"body": "Gracias", "is_internal": True}, format="json"
            ),
            "post",
            "/api/tickets/{id}/comments/",
        ),
        (as_agent.get(f"{detail}comments/"), "get", "/api/tickets/{id}/comments/"),
        # After the PATCH and the transition: events with every kind of display value.
        (as_agent.get(f"{detail}events/"), "get", "/api/tickets/{id}/events/"),
        (as_client.get(reverse("tickets:categories")), "get", "/api/categories/"),
        (as_client.get(reverse("accounts:me")), "get", "/api/me/"),
        (as_agent.get(reverse("accounts:staff")), "get", "/api/staff/"),
        (as_agent.get(reverse("organizations:list")), "get", "/api/organizations/"),
    ]
    for response, method, path in calls:
        check(schema, response, method, path)

    codes = [response.status_code for response, *_ in calls]
    assert codes == [200, 400, 200, 200, 403, 403, 409, 200, 201, 403, 200, 200, 200, 200, 200, 200]


def test_sign_in_responses_match_the_schema(schema, people):
    client, _ = people
    api = APIClient()
    credentials = {"email": client.email, "password": PASSWORD}
    wrong = {"email": client.email, "password": "wrong"}

    token = api.post(reverse("accounts:token"), credentials, format="json")
    calls = [
        (token, "post", "/api/auth/token/"),
        (api.post(reverse("accounts:token"), wrong, format="json"), "post", "/api/auth/token/"),
        (
            api.post(
                reverse("accounts:token-refresh"),
                {"refresh": token.json()["refresh"]},
                format="json",
            ),
            "post",
            "/api/auth/token/refresh/",
        ),
        (
            api.post(reverse("accounts:session"), credentials, format="json"),
            "post",
            "/api/auth/session/",
        ),
        # The cookie set just above.
        (
            api.post(reverse("accounts:session-refresh"), {}, format="json"),
            "post",
            "/api/auth/session/refresh/",
        ),
        (
            api.post(reverse("accounts:session-logout"), {}, format="json"),
            "post",
            "/api/auth/session/logout/",
        ),
        (
            api.post(reverse("accounts:session-refresh"), {}, format="json"),
            "post",
            "/api/auth/session/refresh/",
        ),
    ]
    for response, method, path in calls:
        check(schema, response, method, path)

    assert [response.status_code for response, *_ in calls] == [200, 401, 200, 200, 200, 204, 401]


METRICS = [
    "sla-compliance",
    "response-times",
    "category-trends",
    "agent-workload",
    "daily-backlog",
    "open-ticket-aging",
]


@pytest.mark.parametrize("name", METRICS)
def test_metric_responses_match_the_schema(schema, people, name):
    client, agent = people
    path = f"/api/analytics/{name}/"
    url = reverse(f"analytics:{name}")

    check(schema, api_as(agent).get(url), "get", path)
    other = ClientUserFactory().organization_id
    forbidden = api_as(client).get(url, {"organization": other})
    check(schema, forbidden, "get", path)
    assert forbidden.status_code == 403
    if name != "open-ticket-aging":
        invalid = api_as(agent).get(url, {"start": "2026-05-01", "end": "2026-04-01"})
        check(schema, invalid, "get", path)
        assert invalid.status_code == 400


@pytest.mark.parametrize("name", METRICS)
def test_metric_rows_are_the_columns_of_their_query(schema, name):
    # The rows are passed through from SQL: the schema must list exactly the
    # query's columns, in order. Read from PostgreSQL, so no row is needed.
    path = f"/api/analytics/{name}/"
    view = resolve(path).func.view_class
    period = Period(dt.date(2026, 1, 1), dt.date(2026, 1, 31), None, ZoneInfo("UTC"))
    params = {**period.params(), "now": timezone.now()}
    if hasattr(view, "extra_params"):
        params |= view().extra_params()
    with connection.cursor() as cursor:
        cursor.execute(load(view.query), params)
        columns = [column.name for column in cursor.description]

    body = schema["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    components = schema["components"]["schemas"]
    response = components[body["$ref"].rsplit("/", 1)[1]]
    row = components[response["properties"]["results"]["items"]["$ref"].rsplit("/", 1)[1]]

    assert list(row["properties"]) == columns
