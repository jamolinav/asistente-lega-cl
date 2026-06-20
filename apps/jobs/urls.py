from django.urls import path

from . import api

urlpatterns = [
    path("jobs/next", api.next_job, name="jobs_next"),
    path("jobs/<int:job_id>/progress", api.job_progress, name="jobs_progress"),
    path("jobs/<int:job_id>/result", api.job_result, name="jobs_result"),
]
