from django.urls import path
from .views import RoleList, RoleCreate, RoleUpdate, RoleDelete

app_name = 'roles'


urlpatterns = [
    path("", RoleList.as_view(), name="list"),
    path("create/", RoleCreate.as_view(), name="create"),
    path("<int:pk>/edit/", RoleUpdate.as_view(), name="update"),
    path("<int:pk>/delete/", RoleDelete.as_view(), name="delete"),
]
