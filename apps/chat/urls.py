from django.urls import path

from . import views

urlpatterns = [
    path("", views.conversation_list, name="chat_list"),
    path("nueva/", views.new_conversation, name="chat_new"),
    path("<int:pk>/", views.conversation_detail, name="chat_detail"),
    path("<int:pk>/enviar/", views.post_message, name="chat_post"),
    path("<int:pk>/estado/", views.chat_state, name="chat_state"),
]
