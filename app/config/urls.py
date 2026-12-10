from django.urls import include, path

urlpatterns = [
    path("", include("budzet.urls")),
]
