import django_filters
from core.models import Property, Schedule


class PropertyFilter(django_filters.FilterSet):
    location = django_filters.CharFilter(field_name="address", lookup_expr="icontains")
    category = django_filters.NumberFilter(field_name="category_id")
    listing = django_filters.ChoiceFilter(
        choices=[("rent", "Rent"), ("sale", "Sale")], method="filter_listing"
    )
    min_price = django_filters.NumberFilter(field_name="cost", lookup_expr="gte")
    max_price = django_filters.NumberFilter(field_name="cost", lookup_expr="lte")

    class Meta:
        model = Property
        fields = ["bedrooms", "bathrooms"]

    def filter_listing(self, queryset, name, value):
        return queryset.filter(
            property_type="For Rent" if value == "rent" else "For Sale"
        )


class ScheduleFilter(django_filters.FilterSet):
    class Meta:
        model = Schedule
        fields = ["status", "schedule_date"]
