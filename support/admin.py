from django.contrib import admin

from .models import Conversation, Message


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    can_delete = False
    readonly_fields = ("role", "content", "input_tokens", "output_tokens", "created_at")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "title", "status", "updated_at")
    list_filter = ("status",)
    search_fields = ("user__email", "title")
    readonly_fields = (
        "user",
        "status",
        "error",
        "run_started_at",
        "created_at",
        "updated_at",
    )
    inlines = [MessageInline]
