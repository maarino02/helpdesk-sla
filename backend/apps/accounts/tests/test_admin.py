import pytest
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.accounts.tests.factories import AdminUserFactory, AgentUserFactory
from apps.organizations.tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db

ADD_URL = reverse("admin:accounts_user_add")


@pytest.fixture
def admin_client(client):
    client.force_login(AdminUserFactory(is_staff=True, is_superuser=True))
    return client


@pytest.fixture
def agent(client):
    # Superuser, so Django's permissions allow everything: only the role check
    # stands between the agent and the forms (row-level security would turn
    # their save into a 500).
    agent = AgentUserFactory(is_staff=True, is_superuser=True, full_name="Laura Gil")
    client.force_login(agent)
    return agent


def change_url(user):
    return reverse("admin:accounts_user_change", args=[user.pk])


def change_user_form(user, **overrides):
    data = {
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "organization": user.organization_id or "",
        "is_active": "on",
    }
    return data | overrides


def add_user_form(**overrides):
    data = {
        "email": "Ana@Acme.com",
        "full_name": "Ana García",
        "role": Role.AGENT,
        "organization": "",
        "usable_password": "true",
        "password1": "a-Strong-passw0rd",
        "password2": "a-Strong-passw0rd",
    }
    return data | overrides


def test_add_user_page_renders(admin_client):
    response = admin_client.get(ADD_URL)

    assert response.status_code == 200


def test_change_user_page_renders(admin_client):
    user = AdminUserFactory()

    response = admin_client.get(reverse("admin:accounts_user_change", args=[user.pk]))

    assert response.status_code == 200


def test_admin_creates_user_with_normalized_email(admin_client):
    response = admin_client.post(ADD_URL, add_user_form())

    assert response.status_code == 302  # redirect to the change page on success
    assert User.objects.get(email="ana@acme.com").check_password("a-Strong-passw0rd")


def test_admin_creates_client_user_with_organization(admin_client):
    organization = OrganizationFactory()

    response = admin_client.post(
        ADD_URL, add_user_form(role=Role.CLIENT, organization=organization.pk)
    )

    assert response.status_code == 302
    assert User.objects.get(email="ana@acme.com").organization == organization


def test_admin_shows_form_error_for_client_without_organization(admin_client):
    response = admin_client.post(ADD_URL, add_user_form(role=Role.CLIENT))

    assert response.status_code == 200  # form redisplayed, not a 500
    assert "deben pertenecer a una organización" in response.content.decode()
    assert not User.objects.filter(email="ana@acme.com").exists()


def test_admin_changes_another_user(admin_client):
    user = AgentUserFactory(full_name="Laura Gil")

    response = admin_client.post(
        change_url(user), change_user_form(user, full_name="Laura Gil Ruiz")
    )

    assert response.status_code == 302
    user.refresh_from_db()
    assert user.full_name == "Laura Gil Ruiz"


def test_agent_can_view_users_but_not_change_them(client, agent):
    other = AgentUserFactory()

    changelist = client.get(reverse("admin:accounts_user_changelist"))
    detail = client.get(change_url(other))

    assert changelist.status_code == 200
    assert detail.status_code == 200
    assert 'name="_save"' not in detail.content.decode()


@pytest.mark.parametrize("whose", ["another user", "their own row"])
def test_agent_cannot_save_a_user(client, agent, whose):
    user = AgentUserFactory(full_name="Nuria Campos") if whose == "another user" else agent
    name = user.full_name

    response = client.post(change_url(user), change_user_form(user, full_name="Cambiado"))

    assert response.status_code == 403
    user.refresh_from_db()
    assert user.full_name == name


def test_agent_cannot_add_or_delete_users(client, agent):
    other = AgentUserFactory()

    add = client.post(ADD_URL, add_user_form())
    delete = client.post(reverse("admin:accounts_user_delete", args=[other.pk]), {"post": "yes"})

    assert add.status_code == 403
    assert delete.status_code == 403
    assert not User.objects.filter(email="ana@acme.com").exists()
    assert User.objects.filter(pk=other.pk).exists()


def test_agent_cannot_set_another_users_password(client, agent):
    other = AgentUserFactory(password="old-Passw0rd")
    url = reverse("admin:auth_user_password_change", args=[other.pk])

    response = client.post(url, {"password1": "a-New-passw0rd", "password2": "a-New-passw0rd"})

    assert response.status_code == 403
    other.refresh_from_db()
    assert other.check_password("old-Passw0rd")


def test_agent_still_changes_their_own_password(client, agent):
    # The admin site's own view, outside UserAdmin: the database lets every user
    # update their own password column.
    agent.set_password("old-Passw0rd")
    agent.save()
    client.force_login(agent)

    response = client.post(
        reverse("admin:password_change"),
        {
            "old_password": "old-Passw0rd",
            "new_password1": "a-New-passw0rd",
            "new_password2": "a-New-passw0rd",
        },
    )

    assert response.status_code == 302
    agent.refresh_from_db()
    assert agent.check_password("a-New-passw0rd")
