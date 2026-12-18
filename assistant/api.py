from django.http import Http404
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from .models import Conversation
from .serializers import (
    ConversationListSerializer,
    ConversationSerializer,
    SendMessageSerializer,
)
from .services import AlreadyRunning, send_user_message


class ConversationViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [IsAuthenticated]
    throttle_scope = "assistant"
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        qs = Conversation.objects.filter(user=self.request.user)
        return qs.prefetch_related("messages") if self.action == "retrieve" else qs

    def get_serializer_class(self):
        if self.action in ("create", "messages"):
            return SendMessageSerializer
        if self.action == "list":
            return ConversationListSerializer
        return ConversationSerializer

    def get_throttles(self):
        # Every send costs LLM money, so only sends are throttled.
        if self.action in ("create", "messages"):
            return [ScopedRateThrottle()]
        return super().get_throttles()

    def create(self, request):
        """Start a new conversation with a first message."""
        return self._send(request, conversation_id=None)

    @action(detail=True, methods=["post"])
    def messages(self, request, pk=None):
        """Add a message to a conversation."""
        return self._send(request, conversation_id=pk)

    def _send(self, request, conversation_id):
        serializer = SendMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            conv = send_user_message(
                user=request.user,
                text=serializer.validated_data["message"],
                conversation_id=conversation_id,
            )
        except Conversation.DoesNotExist:
            raise Http404
        except AlreadyRunning as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        # 202: accepted, the answer is being prepared. The client polls GET.
        return Response(
            ConversationSerializer(conv).data, status=status.HTTP_202_ACCEPTED
        )
