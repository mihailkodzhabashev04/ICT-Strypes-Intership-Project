from decimal import Decimal

from rest_framework import serializers

from .models import Holiday, Location, Reservation


class LocationSerializer(serializers.ModelSerializer):
    imageUrl = serializers.URLField(
        source='image_url',
        allow_blank=True,
        required=False,
    )

    class Meta:
        model = Location
        fields = ['id', 'country', 'city', 'street', 'number', 'imageUrl']
        read_only_fields = ['id']


class LocationUpdateSerializer(LocationSerializer):
    id = serializers.IntegerField(min_value=1)


class HolidayWriteSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    startDate = serializers.DateField(source='start_date')
    duration = serializers.IntegerField(min_value=1)
    price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0'),
    )
    freeSlots = serializers.IntegerField(source='free_slots', min_value=0)
    location = serializers.PrimaryKeyRelatedField(
        queryset=Location.objects.all(),
    )


class HolidayUpdateSerializer(HolidayWriteSerializer):
    id = serializers.IntegerField(min_value=1)


class HolidayResponseSerializer(serializers.ModelSerializer):
    startDate = serializers.DateField(source='start_date', read_only=True)
    freeSlots = serializers.SerializerMethodField()
    price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
    )
    location = LocationSerializer(read_only=True)

    class Meta:
        model = Holiday
        fields = [
            'id', 'title', 'startDate', 'duration',
            'price', 'freeSlots', 'location',
        ]

    def get_freeSlots(self, obj):
        return obj.total_capacity - obj.reserved_people


class ReservationWriteSerializer(serializers.Serializer):
    contactName = serializers.CharField(
        source='contact_name',
        max_length=140,
    )
    phoneNumber = serializers.RegexField(
        source='phone_number',
        regex=r'^\+?[0-9][0-9 ()-]*$',
        max_length=50,
    )
    peopleCount = serializers.IntegerField(
        source='people_count',
        min_value=1,
        required=False,
    )
    holiday = serializers.PrimaryKeyRelatedField(
        queryset=Holiday.objects.all(),
    )


class ReservationUpdateSerializer(ReservationWriteSerializer):
    id = serializers.IntegerField(min_value=1)


class ReservationResponseSerializer(serializers.ModelSerializer):
    contactName = serializers.CharField(source='contact_name', read_only=True)
    phoneNumber = serializers.CharField(source='phone_number', read_only=True)
    peopleCount = serializers.IntegerField(
        source='people_count',
        read_only=True,
    )
    holiday = HolidayResponseSerializer(read_only=True)

    class Meta:
        model = Reservation
        fields = [
            'id',
            'contactName',
            'phoneNumber',
            'peopleCount',
            'holiday',
        ]


class RouteOptimizeSerializer(serializers.Serializer):
    startLocationId = serializers.IntegerField(
        min_value=1,
        max_value=9223372036854775807,
    )
    visitLocationIds = serializers.ListField(
        child=serializers.IntegerField(
            min_value=1,
            max_value=9223372036854775807,
        ),
        min_length=1,
        max_length=10,
    )
    returnToStart = serializers.BooleanField()

    def validate(self, data):
        start_id = data["startLocationId"]
        visit_ids = data["visitLocationIds"]

        if len(set(visit_ids)) != len(visit_ids):
            raise serializers.ValidationError(
                {"visitLocationIds": "Destination IDs must be distinct."}
            )

        if start_id in visit_ids:
            raise serializers.ValidationError(
                {"visitLocationIds": "Start location cannot be a destination."}
            )

        all_ids = [start_id, *visit_ids]
        if Location.objects.filter(id__in=all_ids).count() != len(all_ids):
            raise serializers.ValidationError(
                "All location IDs must exist."
            )

        return data
