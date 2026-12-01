"""What each metric endpoint returns, for the OpenAPI schema only.

The views return the rows of their SQL query as they come, so nothing here is
used to build a response: these serializers describe it. Their fields must be
the query's columns, in the same order; tests/test_api_schema.py compares the
published schema with the columns PostgreSQL reports for each query, so a
column added, renamed or removed in a .sql file fails the suite until it is
described here. Meanings are in docs/analytics.md.

Numbers computed with round() reach JSON as numbers (FloatField). Nullable
fields are the ones the SQL can leave empty: a rate with no tickets to divide
by, a median with nothing to aggregate, the open-ended age bucket, the row of
unassigned tickets.
"""

from drf_spectacular.utils import OpenApiResponse, inline_serializer
from rest_framework import serializers

from apps.accounts.models import Role
from apps.core.schema import error, validation_error
from apps.sla.models import Priority

MINUTES = "Business minutes (the client's calendar)."
WALL = "Wall-clock minutes, for comparison."
PERCENT = "Percentage, one decimal; null when there is nothing to divide by."
# Each month has a row per priority plus one for all of them together.
METRIC_PRIORITY = [*Priority.choices, ("all", "All priorities")]


class SlaComplianceRow(serializers.Serializer):
    month = serializers.DateField(help_text="First day of the month.")
    priority = serializers.ChoiceField(choices=METRIC_PRIORITY)
    first_responses = serializers.IntegerField()
    first_responses_met = serializers.IntegerField()
    first_response_rate = serializers.FloatField(allow_null=True, help_text=PERCENT)
    resolutions = serializers.IntegerField()
    resolutions_met = serializers.IntegerField()
    resolution_rate = serializers.FloatField(allow_null=True, help_text=PERCENT)


class ResponseTimesRow(serializers.Serializer):
    month = serializers.DateField(help_text="First day of the month.")
    priority = serializers.ChoiceField(choices=METRIC_PRIORITY)
    first_responses = serializers.IntegerField()
    first_response_median = serializers.FloatField(allow_null=True, help_text=MINUTES)
    first_response_p90 = serializers.FloatField(allow_null=True, help_text=MINUTES)
    first_response_median_wall = serializers.FloatField(allow_null=True, help_text=WALL)
    resolutions = serializers.IntegerField()
    resolution_median = serializers.FloatField(allow_null=True, help_text=MINUTES)
    resolution_p90 = serializers.FloatField(allow_null=True, help_text=MINUTES)
    resolution_median_wall = serializers.FloatField(allow_null=True, help_text=WALL)


class CategoryTrendsRow(serializers.Serializer):
    month = serializers.DateField(help_text="First day of the month.")
    category_id = serializers.IntegerField()
    category = serializers.CharField()
    tickets = serializers.IntegerField(help_text="Created that month, by current category.")
    previous = serializers.IntegerField(help_text="The same, the month before.")
    change = serializers.IntegerField()
    change_pct = serializers.FloatField(allow_null=True, help_text=PERCENT)
    share = serializers.FloatField(allow_null=True, help_text="Percentage of the month's tickets.")
    rank = serializers.IntegerField(help_text="1 for the month's largest category.")


class AgentWorkloadRow(serializers.Serializer):
    # All four null on the row of unassigned tickets.
    agent_id = serializers.IntegerField(allow_null=True)
    full_name = serializers.CharField(allow_null=True)
    role = serializers.ChoiceField(choices=Role.choices, allow_null=True)
    is_active = serializers.BooleanField(allow_null=True)
    open_tickets = serializers.IntegerField(help_text="Open now (new, open or pending).")
    pending = serializers.IntegerField(help_text="Of those, waiting for the client.")
    open_breached = serializers.IntegerField(help_text="Of those, past their resolution deadline.")
    resolved = serializers.IntegerField(help_text="Resolved in the period.")
    resolution_median = serializers.FloatField(allow_null=True, help_text=MINUTES)
    resolved_late = serializers.IntegerField()


class DailyBacklogRow(serializers.Serializer):
    day = serializers.DateField()
    backlog = serializers.IntegerField(help_text="Open at the end of the day (new, open, pending).")
    new = serializers.IntegerField()
    open = serializers.IntegerField()
    pending = serializers.IntegerField()
    created = serializers.IntegerField(help_text="Created that day.")
    resolved = serializers.IntegerField(help_text="Resolved that day.")


class OpenTicketAgingRow(serializers.Serializer):
    bucket = serializers.CharField()
    min_days = serializers.IntegerField()
    max_days = serializers.IntegerField(allow_null=True, help_text="Null for the last bucket.")
    tickets = serializers.IntegerField()
    new = serializers.IntegerField()
    open = serializers.IntegerField()
    pending = serializers.IntegerField()
    resolution_breached = serializers.IntegerField()
    first_response_overdue = serializers.IntegerField()


class PeriodDescription(serializers.Serializer):
    """The period actually used: defaults filled in, a client's own organization."""

    start = serializers.DateField()
    end = serializers.DateField(help_text="Last day, included.")
    organization = serializers.IntegerField(allow_null=True, help_text="Null: every client.")
    time_zone = serializers.CharField(help_text="Days and months are counted in this zone.")


def metric_response(row, *, as_of=False):
    """The body of a metric over a period: the period used, maybe the instant, the rows."""
    fields = {}
    if as_of:
        fields["as_of"] = serializers.DateTimeField(help_text="The instant the rows were taken at.")
    fields["period"] = PeriodDescription()
    fields["results"] = row(many=True)
    name = row.__name__.removesuffix("Row")
    return inline_serializer(name=f"{name}Response", fields=fields)


def snapshot_response(row):
    """The body of a metric of the current state: no period."""
    name = row.__name__.removesuffix("Row")
    return inline_serializer(
        name=f"{name}Response",
        fields={
            "as_of": serializers.DateTimeField(help_text="The instant the rows were taken at."),
            "organization": serializers.IntegerField(allow_null=True),
            "results": row(many=True),
        },
    )


ERRORS = {
    400: validation_error("Invalid period or organization."),
    403: error(
        "A client asking for another organization (code other_organization), or a client "
        "asking for a staff-only metric."
    ),
}


def responses(body) -> dict:
    return {200: OpenApiResponse(body), **ERRORS}
