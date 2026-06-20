from django.contrib import admin

from .models import (
    CausaUserSettings, NotificationKeywordRule, PendingNotification,
    NotificationDigestSettings, NotificationSentLog, CausaUpdateRun, TramiteAnalysis,
)

for m in (CausaUserSettings, NotificationKeywordRule, PendingNotification,
          NotificationDigestSettings, NotificationSentLog, CausaUpdateRun, TramiteAnalysis):
    admin.site.register(m)
