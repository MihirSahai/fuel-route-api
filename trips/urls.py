from django.urls import path

from trips.views import HealthView, RoutePlanView, route_map

urlpatterns = [
    path("v1/route/", RoutePlanView.as_view(), name="route-plan"),
    path("v1/route/<str:plan_id>/map/", route_map, name="route-map"),
    path("health/", HealthView.as_view(), name="health"),
]
