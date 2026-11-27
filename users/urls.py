from django.urls import path
from .views import UserLogin, UserRegister, UserLogout, UserDashboard, UserCreate, UserList, UserUpdate, UserStatusUpdate, UserPasswordUpdate

app_name = 'users'


urlpatterns = [
    path("", UserLogin.as_view(), name="login"),
    path("register/", UserRegister.as_view(), name="register"),
    path("logout/", UserLogout.as_view(), name="logout"),
    path("me/", UserDashboard.as_view(), name="user-dashboard"),
    path("create/", UserCreate.as_view(), name="create"),
    path("members/", UserList.as_view(), name="list"),
    path("<int:pk>/edit/", UserUpdate.as_view(), name="update"),
    path("<int:pk>/status/", UserStatusUpdate.as_view(), name="update-status"),
    path("<int:pk>/password/", UserPasswordUpdate.as_view(), name="update-password"),
]
