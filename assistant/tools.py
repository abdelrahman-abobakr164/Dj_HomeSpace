"""Tools the model may call.

Rules that keep this safe:
- `user` is injected by our code. It is NOT in any schema, so the model
  can never act as somebody else.
- Read tools use your existing selectors. Nothing is exposed that the
  public property pages do not already show (no owner email or phone).
- The only write tool (request_viewing) creates a Pending request, which
  the owner must still accept. The agent has NO tool to accept, refuse,
  edit or delete anything.
- Property descriptions are written by other users, so every tool result
  is untrusted data. The system prompt says so, and the write tool
  validates everything again on the server.
"""

import inspect
import json
import logging
import uuid
from datetime import date as date_cls
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from core.models import Property, Schedule
from core.selectors import property_detail_qs, property_list, schedules_for
from core.tasks import sendemails_to_users

logger = logging.getLogger(__name__)

MAX_RESULTS = 5
MAX_PENDING_REQUESTS = 10
LISTING = {"rent": "For Rent", "sale": "For Sale"}
CATEGORIES = ["House", "Apartment", "Villa", "Compound"]


class ToolError(Exception):
    """A safe message the model may read. Never put internals in it."""


def _number(value, name):
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ToolError(f"{name} must be a number.")


def _integer(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be a whole number.")


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise ToolError("Invalid property_id. Use an id from search_properties.")


def _money(value):
    return int(value) if value is not None else None


def _brief(prop):
    return {
        "id": str(prop.id),
        "name": prop.name,
        "address": prop.address,
        "category": prop.category.name,
        "listing": prop.property_for,
        "price": _money(prop.cost),
        "bedrooms": prop.bedrooms,
        "bathrooms": prop.bathrooms,
        "meter": _money(prop.meter),
        "url": reverse("property", kwargs={"id": prop.id}),
    }


def search_properties(
    user,
    *,
    location=None,
    listing=None,
    category=None,
    min_price=None,
    max_price=None,
    min_bedrooms=None,
    min_bathrooms=None,
):
    qs = property_list().filter(available=True)

    if location:
        qs = qs.filter(address__icontains=str(location)[:100])
    if listing:
        if listing not in LISTING:
            raise ToolError("listing must be 'rent' or 'sale'.")
        qs = qs.filter(property_for=LISTING[listing])
    if category:
        qs = qs.filter(category__name__iexact=str(category))
    if min_price is not None:
        qs = qs.filter(cost__gte=_number(min_price, "min_price"))
    if max_price is not None:
        qs = qs.filter(cost__lte=_number(max_price, "max_price"))
    if min_bedrooms is not None:
        qs = qs.filter(bedrooms__gte=_integer(min_bedrooms, "min_bedrooms"))
    if min_bathrooms is not None:
        qs = qs.filter(bathrooms__gte=_integer(min_bathrooms, "min_bathrooms"))

    total = qs.count()
    rows = [_brief(p) for p in qs[:MAX_RESULTS]]
    return {"total_found": total, "showing": len(rows), "properties": rows}


def get_property_details(user, *, property_id):
    try:
        prop = property_detail_qs().get(pk=_uuid(property_id))
    except Property.DoesNotExist:
        raise ToolError("Property not found.")

    data = _brief(prop)
    data.update(
        {
            "description": prop.description[:600],
            "discount_price": _money(prop.discount_price),
            "security_deposit": _money(prop.security_deposit),
            "available_now": prop.available,
            "available_at": (
                prop.available_at.isoformat() if prop.available_at else None
            ),
            "interior_features": [f.name for f in prop.interior_features.all()],
            "building_amenities": [a.name for a in prop.building_amenities.all()],
            "owner_first_name": prop.agent.first_name,
        }
    )
    return data


def list_my_viewing_requests(user, *, box="sent"):
    if box not in ("sent", "received"):
        raise ToolError("box must be 'sent' or 'received'.")
    rows = []
    for s in schedules_for(user, box)[:10]:
        other = s.receiver if box == "sent" else s.sender
        rows.append(
            {
                "request_id": s.id,
                "property": s.properties.name,
                "property_id": str(s.properties_id),
                "subject": s.subject,
                "status": s.status,
                "date": s.schedule_date.isoformat(),
                "other_person": other.first_name,
            }
        )
    return {"requests": rows}


@transaction.atomic
def request_viewing(user, *, property_id, viewing_date, message=""):
    try:
        prop = Property.objects.select_related("agent").get(pk=_uuid(property_id))
    except Property.DoesNotExist:
        raise ToolError("Property not found.")

    try:
        day = date_cls.fromisoformat(str(viewing_date))
    except ValueError:
        raise ToolError("viewing_date must look like 2026-12-31.")

    if prop.agent_id == user.id:
        raise ToolError(
            "The user owns this property, so they cannot request a viewing."
        )
    if day < timezone.localdate():
        raise ToolError("That date has already passed.")

    mine = Schedule.objects.filter(sender=user, status="Pending")
    if mine.filter(properties=prop, schedule_date=day).exists():
        raise ToolError(
            "The user already has a pending request for this property and date."
        )
    if mine.count() >= MAX_PENDING_REQUESTS:
        raise ToolError("Too many pending requests. Ask the user to wait for answers.")

    schedule = Schedule.objects.create(
        sender=user,
        receiver=prop.agent,
        properties=prop,
        subject="Scheduling a viewing",
        message=str(message)[:300],
        schedule_date=day,
    )

    body = (
        f"{user.username} wants to view {prop.name} on {day}.\n"
        f"Message: {schedule.message or '-'}\n"
        "Sent through the HomeSpace assistant."
    )
    transaction.on_commit(
        lambda: sendemails_to_users.delay(
            subject=schedule.subject,
            message=body,
            from_email=user.email,
            recipient_list=prop.agent.email,
        )
    )
    return {
        "request_id": schedule.id,
        "status": schedule.status,
        "property": prop.name,
        "date": day.isoformat(),
    }


TOOLS = [
    {
        "name": "search_properties",
        "description": (
            "Search available properties. All filters are optional. Returns at most "
            f"{MAX_RESULTS} results plus total_found. Use it before answering any "
            "question about what is available."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "location": {
                    "type": "string",
                    "description": "Part of the address, e.g. 'Maadi'.",
                },
                "listing": {"type": "string", "enum": ["rent", "sale"]},
                "category": {"type": "string", "enum": CATEGORIES},
                "min_price": {
                    "type": "number",
                    "description": "Rent per period or sale price.",
                },
                "max_price": {
                    "type": "number",
                    "description": "Rent per period or sale price.",
                },
                "min_bedrooms": {"type": "integer", "minimum": 0},
                "min_bathrooms": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_property_details",
        "description": "Full details of one property: description, features, amenities, availability.",
        "input_schema": {
            "type": "object",
            "properties": {
                "property_id": {
                    "type": "string",
                    "description": "The id from search_properties.",
                }
            },
            "required": ["property_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_my_viewing_requests",
        "description": "The current user's viewing requests: 'sent' (they asked) or 'received' (on their own properties).",
        "input_schema": {
            "type": "object",
            "properties": {"box": {"type": "string", "enum": ["sent", "received"]}},
            "additionalProperties": False,
        },
    },
    {
        "name": "request_viewing",
        "description": (
            "Send a viewing request to the property owner for the current user. "
            "Only call it after the user clearly confirmed the property and the date and the purpose of viewing."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "property_id": {"type": "string"},
                "viewing_date": {
                    "type": "string",
                    "description": "ISO date, e.g. 2026-12-31.",
                },
                "message": {
                    "type": "string",
                    "description": "Optional short note, max 300 characters.",
                },
            },
            "required": ["property_id", "viewing_date"],
            "additionalProperties": False,
        },
    },
]

REGISTRY = {
    "search_properties": search_properties,
    "get_property_details": get_property_details,
    "list_my_viewing_requests": list_my_viewing_requests,
    "request_viewing": request_viewing,
}


def run_tool(name, tool_input, user):
    """Run one tool call. Returns (json_text, is_error). Never raises."""
    func = REGISTRY.get(name)
    if func is None:
        return json.dumps({"error": f"Unknown tool: {name}."}), True
    if not isinstance(tool_input, dict):
        return json.dumps({"error": "Tool input must be an object."}), True
    try:
        inspect.signature(func).bind(user, **tool_input)
    except TypeError:
        return json.dumps({"error": "Invalid arguments for this tool."}), True

    try:
        result = func(user, **tool_input)
    except ToolError as exc:
        return json.dumps({"error": str(exc)}), True
    except Exception:
        logger.exception("Tool %s failed", name)
        return (
            json.dumps({"error": "The tool failed. Tell the user to try again."}),
            True,
        )
    return json.dumps(result, default=str), False
