import logging

from celery import shared_task

from .agent import run_agent
from .models import Conversation

logger = logging.getLogger(__name__)


@shared_task(acks_late=False, soft_time_limit=90, time_limit=120)
def run_assistant(conversation_id):
    try:
        run_agent(conversation_id)
    except Exception:
        logger.exception("Assistant run failed for conversation %s", conversation_id)
        Conversation.objects.filter(pk=conversation_id).update(
            status=Conversation.Status.FAILED,
            error="Something went wrong. Please try again.",
        )
    else:
        Conversation.objects.filter(pk=conversation_id).update(
            status=Conversation.Status.IDLE, error=""
        )
