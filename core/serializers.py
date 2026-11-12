from django.utils import timezone
from rest_framework import serializers
from phonenumber_field.formfields import PhoneNumberField

from core.models import *

class GallerySerializer(serializers.ModelSerializer):
    class Meta:
        model = Gallery
        fields = ["id", "images"]


class PropertyListSerializer(serializers.ModelSerializer):
    category = serializers.CharField(source="category.name", read_only=True)
    cost = serializers.DecimalField(max_digits=7, decimal_places=0, read_only=True)

    class Meta:
        model = Property
        fields = [
            "id",
            "name",
            "main_image",
            "address",
            "category",
            "property_for",
            "bedrooms",
            "bathrooms",
            "meter",
            "cost",
            "available",
        ]
        read_only_fields = fields


class PropertyDetailSerializer(PropertyListSerializer):
    agent = serializers.CharField(source="agent.username", read_only=True)
    gallery = GallerySerializer(source="gallaries", many=True, read_only=True)
    interior_features = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="name"
    )
    building_amenities = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="name"
    )

    class Meta(PropertyListSerializer.Meta):
        fields = PropertyListSerializer.Meta.fields + [
            "description",
            "rent",
            "price",
            "discount_price",
            "security_deposit",
            "agent",
            "gallery",
            "interior_features",
            "building_amenities",
            "available_at",
            "published_at",
        ]
        read_only_fields = fields


class PropertyWriteSerializer(serializers.ModelSerializer):
    main_image = (
        serializers.ImageField()
    )

    class Meta:
        model = Property
        fields = [
            "name",
            "main_image",
            "address",
            "description",
            "category",
            "rent",
            "price",
            "discount_price",
            "security_deposit",
            "bedrooms",
            "bathrooms",
            "meter",
            "interior_features",
            "building_amenities",
            "available_at",
        ]

    def validate_available_at(self, value):
        if value and value < timezone.localdate():
            raise serializers.ValidationError("Date is in the past.")
        return value

    def validate(self, attrs):
        def pick(field):  
            return (
                attrs[field] if field in attrs else getattr(self.instance, field, None)
            )

        rent, price, discount = pick("rent"), pick("price"), pick("discount_price")
        if not (rent or price):
            raise serializers.ValidationError("Send rent or price.")
        if discount and price and discount >= price:
            raise serializers.ValidationError(
                {"discount_price": "Must be lower than price."}
            )
        attrs["property_type"] = (
            "For Rent" if rent else "For Sale"
        )
        return attrs


class GalleryUploadSerializer(serializers.Serializer):
    images = serializers.ListField(
        child=serializers.ImageField(
            validators=["jpg", "jpeg", "png", "webp"]
        ),
        min_length=1,
        max_length=10,
    )

    def validate_images(self, files):
        if any(f.size > 5 * 1024 * 1024 for f in files):
            raise serializers.ValidationError("Each image must be under 5 MB.")
        return files


class ScheduleCreateSerializer(serializers.Serializer):
    property = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(), source="prop"
    )
    subject = serializers.ChoiceField(choices=Schedule_TYPE)
    schedule_date = serializers.DateField()
    message = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default=""
    )
    phone = PhoneNumberField(region="EG", required=False)

    def validate_schedule_date(self, value):
        if value < timezone.localdate():
            raise serializers.ValidationError("Date is in the past.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.phone and not attrs.get("phone"):
            raise serializers.ValidationError({"phone": "Required the first time."})
        return attrs


class ScheduleSerializer(serializers.ModelSerializer):
    property = serializers.CharField(source="properties.name", read_only=True)
    property_id = serializers.UUIDField(source="properties_id", read_only=True)
    sender = serializers.CharField(source="sender.username", read_only=True)
    receiver = serializers.CharField(source="receiver.username", read_only=True)

    class Meta:
        model = Schedule
        fields = [
            "id",
            "property",
            "property_id",
            "sender",
            "receiver",
            "subject",
            "message",
            "status",
            "schedule_date",
        ]
        read_only_fields = fields
