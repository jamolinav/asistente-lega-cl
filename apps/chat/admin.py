from django.contrib import admin

from .models import Conversation, ChatMessage, ToolInvocation


class ChatMessageInline(admin.TabularInline):
    model = ChatMessage
    extra = 0


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("__str__", "organization", "user", "causa", "updated_at")
    inlines = [ChatMessageInline]


@admin.register(ToolInvocation)
class ToolInvocationAdmin(admin.ModelAdmin):
    list_display = ("tool_name", "conversation", "ok", "ms", "created_at")
    list_filter = ("ok", "tool_name")
