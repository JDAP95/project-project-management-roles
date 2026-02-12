from django.urls import path
from .views import ProjectList, ProjectDetail, ProjectCreate, ProjectUpdate, ProjectDelete

app_name = 'projects'


urlpatterns = [
    path("", ProjectList.as_view(), name="list"),
    path("create/", ProjectCreate.as_view(), name="create"),
    path("int:<pk>/", ProjectDetail.as_view(), name="detail"),
    path("int:<pk>/edit", ProjectUpdate.as_view(), name="update"),
    path("int:<pk>/delete", ProjectDelete.as_view(), name="delete"),
]
