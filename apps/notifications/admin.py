from django.contrib import admin

from .models import (
    CausaUserSettings, NotificationKeywordRule, NotificationPreference, PendingNotification,
    NotificationDigestSettings, NotificationSentLog, CausaUpdateRun, TramiteAnalysis,
)


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "enabled", "cadence", "send_time", "send_mode",
                    "urgent_immediate", "last_scheduled_sent_at")
    list_filter = ("enabled", "cadence", "send_mode", "urgent_immediate")
    search_fields = ("user__email",)


for m in (CausaUserSettings, NotificationKeywordRule, PendingNotification,
          NotificationDigestSettings, NotificationSentLog, CausaUpdateRun, TramiteAnalysis):
    admin.site.register(m)
