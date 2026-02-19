from django.urls import path
from .views import TaskList, TaskDetail, TaskCreate, TaskUpdate, TaskDelete

app_name = 'tasks'


urlpatterns = [
    path("", TaskList.as_view(), name="list"),
    path("create/", TaskCreate.as_view(), name="create"),
    path("int:<pk>/", TaskDetail.as_view(), name="detail"),
    path("int:<pk>/edit", TaskUpdate.as_view(), name="update"),
    path("int:<pk>/delete", TaskDelete.as_view(), name="delete"),
]