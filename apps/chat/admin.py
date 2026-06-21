from django.contrib import admin

from .models import Conversation, ChatMessage, SuggestedQuestion, ToolInvocation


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


@admin.register(SuggestedQuestion)
class SuggestedQuestionAdmin(admin.ModelAdmin):
    list_display = ("text", "scope", "order", "is_active")
    list_editable = ("scope", "order", "is_active")
    list_filter = ("scope", "is_active")
    search_fields = ("text",)
