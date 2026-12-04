from django.urls import path
from .views import ChatList, ChatDetail, ChatPrivateCreate, ChatMarkAsRead

app_name = 'messaging'

urlpatterns = [
    path("projects/<int:project_id>/chats/", ChatList.as_view(), name="chat_list"),
    path("projects/<int:project_id>/chats/create/", ChatPrivateCreate.as_view(), name="chat_create"),
    path("projects/<int:project_id>/chats/<int:pk>/", ChatDetail.as_view(), name="chat_detail"),
    path("projects/<int:project_id>/chats/<int:pk>/read/", ChatMarkAsRead.as_view(), name="chat_mark_as_read"),
]

