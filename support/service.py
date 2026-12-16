from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Conversation, Message
from .tasks import run_assistant

STALE_AFTER = timedelta(minutes=3)


class AlreadyRunning(Exception):
    pass


def _is_stale(conv):
    started = conv.run_started_at
    return started is None or timezone.now() - started > STALE_AFTER


@transaction.atomic
def send_user_message(*, user, text, conversation_id=None):
    """Save the user's message and start the agent in the background."""
    if conversation_id is None:
        conv = Conversation.objects.create(user=user, title=text[:80])
    else:
        # Lock the row: two quick sends must not start two runs.
        conv = Conversation.objects.select_for_update().get(
            pk=conversation_id, user=user
        )
        if conv.status == Conversation.Status.RUNNING and not _is_stale(conv):
            raise AlreadyRunning("The assistant is still answering. Please wait.")

    Message.objects.create(conversation=conv, role=Message.Role.USER, content=text)
    conv.status = Conversation.Status.RUNNING
    conv.error = ""
    conv.run_started_at = timezone.now()
    conv.save(update_fields=["status", "error", "run_started_at", "updated_at"])

    transaction.on_commit(lambda: run_assistant.delay(conv.pk))
    return conv
