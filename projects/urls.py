from django.urls import path

from .views import (
    ProjectList,
    ProjectDetail,
    ProjectCreate,
    ProjectUpdate,
    ProjectDelete,
    ProjectDashboard,
    GlobalDashboard,
)

from tasks.views import (
    TaskCreate,
    TaskUpdate,
    TaskProgressUpdate,
    TaskDelete,
)


app_name = "projects"


urlpatterns = [

    # ======================================================
    # PROJECTS
    # ======================================================

    path("", ProjectList.as_view(), name="list"),

    path(
        "global-dashboard/",
        GlobalDashboard.as_view(),
        name="global_dashboard",
    ),

    path("create/", ProjectCreate.as_view(), name="create"),

    path("<int:pk>/", ProjectDetail.as_view(), name="detail"),

    path(
        "<int:project_pk>/dashboard/",
        ProjectDashboard.as_view(),
        name="dashboard",
    ),

    path(
        "<int:pk>/edit/",
        ProjectUpdate.as_view(),
        name="update",
    ),

    path(
        "<int:pk>/delete/",
        ProjectDelete.as_view(),
        name="delete",
    ),

    # ======================================================
    # PROJECT TASKS
    # ======================================================

    path(
        "<int:pk>/tasks/create/",
        TaskCreate.as_view(),
        name="task_create",
    ),

    path(
        "<int:project_pk>/tasks/<int:pk>/edit/",
        TaskUpdate.as_view(),
        name="task_update",
    ),

    path(
        "<int:project_pk>/tasks/<int:pk>/progress/",
        TaskProgressUpdate.as_view(),
        name="task_progress",
    ),

    path(
        "<int:project_pk>/tasks/<int:pk>/delete/",
        TaskDelete.as_view(),
        name="task_delete",
    ),
]