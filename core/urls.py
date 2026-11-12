from django.urls import path, include
from .views import *
from .api import *
from rest_framework.routers import SimpleRouter

router = SimpleRouter()
router.register("properties", PropertyViewSet, basename="property")
router.register("schedules", ScheduleViewSet, basename="schedules")

urlpatterns = [
    path("", index, name="index"),
    path("properties/", properties, name="properties"),
    path("services/", services, name="services"),
    path("privacy-policy/", privacy, name="privacy"),
    path("terms-of-Service/", terms, name="terms"),
    path("<str:username>/Add-Property/", add_property, name="add-property"),
    path("contact/<uuid:id>/", contact_agent, name="contact-agent"),
    path("update/<uuid:id>/", property_update, name="property_update"),
    path("delete/<uuid:id>/", property_delete, name="property_delete"),
    path("property/<uuid:id>/", property_detail, name="property"),
    path("service/<str:slug>/", service_detail, name="service"),
    # API
    path("api/v1/", include(router.urls)),
]
