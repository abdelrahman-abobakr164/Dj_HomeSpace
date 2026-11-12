from django.db.models.functions import Coalesce
from django.forms.fields import DecimalField
from django.db.models import DecimalField
from core.models import Property, Schedule


def property_list():
    return Property.objects.select_related("category").annotate(
        cost=Coalesce("rent", "price", output_field=DecimalField())
    )


def property_detail_qs():
    return (
        property_list()
        .select_related("agent")
        .prefetch_related("gallaries", "interior_features", "building_amenities")
    )


def schedules_for(user, box):
    field = "sender" if box == "sent" else "receiver"
    return Schedule.objects.filter(**{field: user}).select_related(
        "properties", "sender", "receiver"
    )
