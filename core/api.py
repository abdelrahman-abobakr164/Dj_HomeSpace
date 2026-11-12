from rest_framework.permissions import IsAuthenticatedOrReadOnly, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework import viewsets
from rest_framework import mixins
from rest_framework import status
from django.http import Http404

from .serializers import *
from .filters import *
from .selectors import *
from .permissions import *
from .services import *


class PropertyViewSet(viewsets.ModelViewSet):
    lookup_field = "id"
    filterset_class = PropertyFilter
    ordering_fields = ["cost", "published_at"]

    def get_queryset(self):
        return property_detail_qs() if self.action == "retrieve" else property_list()

    def get_serializer_class(self):
        if self.action == "list":
            return PropertyListSerializer
        if self.action == "retrieve":
            return PropertyDetailSerializer
        return PropertyWriteSerializer

    def get_permissions(self):
        permissions = [IsAuthenticatedOrReadOnly(), IsAgentOrReadOnly()]
        if self.action == "create":
            permissions.append(HasPhone())
        return permissions

    def perform_create(self, serializer):
        serializer.save(agent=self.request.user)

    @action(detail=True, methods=["post"])
    def images(self, request, id=None):
        prop = self.get_object()
        serializer = GalleryUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            add_gallery_images(prop=prop, images=serializer.validated_data["images"])
        except GalleryFull as exc:
            return Response(
                {"detail": f"Max {exc.limit} images per property."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_201_CREATED)


class ScheduleViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [IsAuthenticated]
    filterset_class = ScheduleFilter
    throttle_scope = "schedule"
    lookup_value_regex = r"\d+"

    def get_throttles(self):
        if self.action == "create": 
            return [ScopedRateThrottle()]
        return super().get_throttles()

    def get_queryset(self):
        return schedules_for(self.request.user, self.request.query_params.get("box"))

    def get_serializer_class(self):
        return (
            ScheduleCreateSerializer if self.action == "create" else ScheduleSerializer
        )

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            schedule = request_viewing(sender=request.user, **serializer.validated_data)
        except (OwnProperty, AlreadyRequested) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(
            ScheduleSerializer(schedule).data, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        return self._decide(pk, "Accepted")

    @action(detail=True, methods=["post"])
    def refuse(self, request, pk=None):
        return self._decide(pk, "Refused")

    def _decide(self, pk, new_status):
        try:
            schedule = decide_schedule(
                schedule_id=pk, receiver=self.request.user, new_status=new_status
            )
        except Schedule.DoesNotExist:
            raise Http404
        except (AlreadyDecided, DateInPast) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(ScheduleSerializer(schedule).data)
