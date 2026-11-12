from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsAgentOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        return request.method in SAFE_METHODS or obj.agent_id == request.user.id


class HasPhone(BasePermission):
    message = "Add your phone number before listing a property."

    def has_permission(self, request, view):
        return bool(request.user.is_authenticated and request.user.phone)
