from django.urls import path
from .views import UserLogin, UserRegister, UserLogout, UserDashboard

app_name = 'users'


urlpatterns = [
    path("", UserLogin.as_view(), name="login"),
    path("register/", UserRegister.as_view(), name="register"),
    path("logout/", UserLogout.as_view(), name="logout"),
    path("me/", UserDashboard.as_view(), name="user-dashboard"),
]
