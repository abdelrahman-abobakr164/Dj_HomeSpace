from django.db import transaction
from django.utils import timezone

from .models import Schedule
from .tasks import sendemails_to_users


class AlreadyDecided(Exception):
    pass


class DateInPast(Exception):
    pass


@transaction.atomic
def decide_schedule(*, schedule_id, receiver, new_status):
    schedule = (
        Schedule.objects.select_for_update(of=("self",))
        .select_related("properties", "sender", "receiver")
        .get(pk=schedule_id, receiver=receiver)
    )
    if schedule.status != "Pending":
        raise AlreadyDecided("This request was already answered.")
    if schedule.schedule_date < timezone.localdate():
        raise DateInPast("The date has passed.")
    schedule.status = new_status
    schedule.save(update_fields=["status"])
    transaction.on_commit(
        lambda: sendemails_to_users.delay(
            f"{schedule.subject} Is {new_status}",
            f"Your {schedule.subject} for {schedule.properties.name} "
            f"on {schedule.schedule_date} is {new_status}.",
            schedule.receiver.email,
            schedule.sender.email,
        )
    )
    return schedule
