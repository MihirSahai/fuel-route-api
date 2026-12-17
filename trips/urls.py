from django.urls import path

from trips.views import HealthView, RoutePlanView

urlpatterns = [
    path("v1/route/", RoutePlanView.as_view(), name="route-plan"),
    path("health/", HealthView.as_view(), name="health"),
]
