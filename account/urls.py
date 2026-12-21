
from django.urls import path

from .views import (
    UserLoginView,
    UserLogoutView,
    ProfileView,
    UserPasswordChangeView,
)


app_name = "account"

urlpatterns = [
    path("login/", UserLoginView.as_view(), name="login"),
    path("logout/", UserLogoutView.as_view(), name="logout"),

    path("profile/", ProfileView.as_view(), name="profile"),

    path(
        "password/change/",
        UserPasswordChangeView.as_view(),
        name="password_change",
    ),
]
