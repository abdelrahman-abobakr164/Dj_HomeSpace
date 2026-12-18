from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .api import ConversationViewSet

router = SimpleRouter()
router.register(
    "assistant/conversations", ConversationViewSet, basename="assistant-conversation"
)

urlpatterns = [path("api/v1/", include(router.urls))]
