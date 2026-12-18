from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Conversation, Message


class SendMessageSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=1000)


class MessageSerializer(serializers.ModelSerializer):
    text = serializers.CharField(read_only=True)

    class Meta:
        model = Message
        fields = ("id", "role", "text", "created_at")


class ConversationListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ("id", "title", "status", "updated_at")


class ConversationSerializer(serializers.ModelSerializer):
    messages = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ("id", "title", "status", "error", "messages")

    @extend_schema_field(MessageSerializer(many=True))
    def get_messages(self, conv):
        visible = [m for m in conv.messages.all() if m.is_visible]
        return MessageSerializer(visible[-50:], many=True).data
