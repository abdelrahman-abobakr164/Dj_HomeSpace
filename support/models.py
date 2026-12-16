from django.conf import settings
from django.db import models


class Conversation(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        RUNNING = "running", "Running"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_conversations",
    )
    title = models.CharField(max_length=100, blank=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.IDLE
    )
    error = models.CharField(max_length=255, blank=True)
    run_started_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.user_id}: {self.title or self.pk}"


class Message(models.Model):
    """One turn, stored exactly as the LLM API wants it.

    content is either a plain string (a real user message) or a list of
    blocks (text / tool_use / tool_result). Replaying history is then just
    [{"role": m.role, "content": m.content}, ...] and the tool calls stay
    in the database as an audit trail.
    """

    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.JSONField()
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["conversation", "id"])]

    def __str__(self):
        return f"{self.role} #{self.pk}"

    @property
    def text(self):
        if isinstance(self.content, str):
            return self.content
        parts = [b.get("text", "") for b in self.content if b.get("type") == "text"]
        return "\n".join(p for p in parts if p).strip()

    @property
    def is_visible(self):
        """Show real user messages and final answers, hide tool steps."""
        if self.role == self.Role.USER:
            return isinstance(self.content, str)
        if isinstance(self.content, str):
            return True
        return not any(b.get("type") == "tool_use" for b in self.content)
