from django.urls import path
from .views import ProjectList, ProjectDetail, ProjectCreate, ProjectUpdate, ProjectDelete, ProjectUserCreate, ProjectDashboard, GlobalDashboard
from tasks.views import TaskCreate, TaskUpdate, TaskDelete

app_name = 'projects'


urlpatterns = [
    path("", ProjectList.as_view(), name="list"),
    path("global-dashboard/", GlobalDashboard.as_view(), name="global_dashboard"),
    path("create/", ProjectCreate.as_view(), name="create"),
    path("<int:pk>/", ProjectDetail.as_view(), name="detail"),
    path("<int:project_pk>/dashboard/", ProjectDashboard.as_view(), name="dashboard"),
    path("<int:pk>/users/create/", ProjectUserCreate.as_view(), name="user_create"),
    path("<int:pk>/tasks/create/", TaskCreate.as_view(), name="task_create"),
    path("<int:project_pk>/tasks/<int:pk>/edit/", TaskUpdate.as_view(), name="task_update"),
    path("<int:project_pk>/tasks/<int:pk>/delete/", TaskDelete.as_view(), name="task_delete"),
    path("<int:pk>/edit/", ProjectUpdate.as_view(), name="update"),
    path("<int:pk>/delete/", ProjectDelete.as_view(), name="delete"),
]