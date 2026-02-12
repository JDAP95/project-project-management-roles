from django.urls import path
from .views import AssignmentList, AssignmentDetail, AssignmentCreate, AssignmentUpdate, AssignmentDelete

app_name = 'assignments'


urlpatterns = [
    path("", AssignmentList.as_view(), name="list"),
    path("create/", AssignmentCreate.as_view(), name="create"),
    path("<int:pk>/", AssignmentDetail.as_view(), name="detail"),
    path("<int:pk>/edit/", AssignmentUpdate.as_view(), name="update"),
    path("<int:pk>/delete/", AssignmentDelete.as_view(), name="delete"),
]
