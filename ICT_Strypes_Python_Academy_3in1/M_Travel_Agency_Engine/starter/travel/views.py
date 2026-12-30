"""The Location resource is the completed contract example; other resources
are exercises.
"""
from django.db import transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from rest_framework import serializers
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Holiday, Location, Reservation, TransferCost
from .route_optimizer import NoRouteError, best_route
from .serializers import (
    HolidayResponseSerializer,
    HolidayUpdateSerializer,
    HolidayWriteSerializer,
    LocationSerializer,
    LocationUpdateSerializer,
    ReservationResponseSerializer,
    ReservationUpdateSerializer,
    ReservationWriteSerializer,
    RouteOptimizeSerializer,
)


class LocationsCollection(APIView):
    def get(self, request):
        locations = Location.objects.order_by('id')
        return Response(LocationSerializer(locations, many=True).data)

    def post(self, request):
        serializer = LocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        location = serializer.save()
        return Response(LocationSerializer(location).data, status=200)

    def put(self, request):
        serializer = LocationUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        location = get_object_or_404(
            Location,
            pk=serializer.validated_data['id'],
        )
        updated = LocationSerializer(
            instance=location,
            data=request.data,
            partial=False,
        )
        updated.is_valid(raise_exception=True)
        return Response(LocationSerializer(updated.save()).data, status=200)


class LocationDetail(APIView):
    def get(self, request, **kwargs):
        location = get_object_or_404(Location, pk=kwargs['location_id'])
        return Response(LocationSerializer(location).data)

    def delete(self, request, **kwargs):
        location = get_object_or_404(Location, pk=kwargs['location_id'])
        if location.holidays.exists():
            return Response(
                {
                    'code': 'LOCATION_IN_USE',
                    'detail': 'Location is used by a holiday.',
                },
                status=409,
            )
        try:
            location.delete()
        except ProtectedError:
            return Response(
                {
                    'code': 'LOCATION_IN_USE',
                    'detail': 'Location is used by a holiday.',
                },
                status=409,
            )
        return Response(True, status=200)


class ExamCollection(APIView):
    def get(self, request, *args, **kwargs):
        return Response({'code': 'NOT_IMPLEMENTED'}, status=501)

    def post(self, request, *args, **kwargs):
        return Response({'code': 'NOT_IMPLEMENTED'}, status=501)

    def put(self, request, *args, **kwargs):
        return Response({'code': 'NOT_IMPLEMENTED'}, status=501)


class ExamDetail(APIView):
    def get(self, request, *args, **kwargs):
        return Response({'code': 'NOT_IMPLEMENTED'}, status=501)

    def delete(self, request, *args, **kwargs):
        return Response({'code': 'NOT_IMPLEMENTED'}, status=501)


class HolidayFilterSerializer(serializers.Serializer):
    location = serializers.CharField(required=False, allow_blank=True)
    startDate = serializers.DateField(source='start_date', required=False)
    duration = serializers.IntegerField(min_value=1, required=False)


class HolidaysCollection(APIView):
    def get(self, request):
        filters = HolidayFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)

        holidays = Holiday.objects.select_related('location').order_by('id')
        data = filters.validated_data

        if data.get('location'):
            location = data['location']
            holidays = holidays.filter(
                Q(location__city__icontains=location)
                | Q(location__country__icontains=location)
            )

        if 'start_date' in data:
            holidays = holidays.filter(start_date=data['start_date'])

        if 'duration' in data:
            holidays = holidays.filter(duration=data['duration'])

        return Response(HolidayResponseSerializer(holidays, many=True).data)

    def post(self, request):
        serializer = HolidayWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = dict(serializer.validated_data)
        free_slots = data.pop('free_slots')
        holiday = Holiday.objects.create(total_capacity=free_slots, **data)

        return Response(HolidayResponseSerializer(holiday).data, status=200)

    def put(self, request):
        serializer = HolidayUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = dict(serializer.validated_data)
        holiday_id = data.pop('id')
        free_slots = data.pop('free_slots')

        with transaction.atomic():
            holiday = get_object_or_404(
                Holiday.objects.select_for_update(),
                pk=holiday_id,
            )
            reserved_people = holiday.reserved_people

            for field, value in data.items():
                setattr(holiday, field, value)

            holiday.total_capacity = free_slots + reserved_people
            holiday.save()

            response_data = HolidayResponseSerializer(holiday).data

        return Response(response_data, status=200)


class HolidayDetail(APIView):
    def get(self, request, **kwargs):
        holiday = get_object_or_404(
            Holiday.objects.select_related('location'),
            pk=kwargs['holiday_id'],
        )
        return Response(HolidayResponseSerializer(holiday).data)

    def delete(self, request, **kwargs):
        try:
            with transaction.atomic():
                holiday = get_object_or_404(
                    Holiday.objects.select_for_update(),
                    pk=kwargs['holiday_id'],
                )
                if holiday.reservations.exists():
                    return Response(
                        {
                            'code': 'HOLIDAY_HAS_RESERVATIONS',
                            'detail': 'Holiday has active reservations.',
                        },
                        status=409,
                    )
                holiday.delete()
        except ProtectedError:
            return Response(
                {
                    'code': 'HOLIDAY_HAS_RESERVATIONS',
                    'detail': 'Holiday has active reservations.',
                },
                status=409,
            )

        return Response(True, status=200)


class ReservationsCollection(ExamCollection):
    def get(self, request, *args, **kwargs):
        reservations = Reservation.objects.select_related(
            "holiday__location"
        ).order_by("id")

        return Response(
            ReservationResponseSerializer(reservations, many=True).data
        )

    def put(self, request, *args, **kwargs):
        serializer = ReservationUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            reservation = get_object_or_404(
                Reservation.objects.select_for_update(),
                pk=data["id"],
            )

            source_id = reservation.holiday_id
            destination_id = data["holiday"].pk

            holidays = {}
            for holiday_id in sorted({source_id, destination_id}):
                holidays[holiday_id] = get_object_or_404(
                    Holiday.objects.select_for_update(),
                    pk=holiday_id,
                )

            destination = holidays[destination_id]
            people_count = data.get(
                "people_count",
                reservation.people_count,
            )

            free_slots = (
                destination.total_capacity - destination.reserved_people
            )
            if source_id == destination_id:
                free_slots += reservation.people_count
            if people_count > free_slots:
                return Response(
                    {
                        "code": "NO_FREE_SLOTS",
                        "detail": "Not enough places remain.",
                    },
                    status=409,
                )

            reservation.contact_name = data["contact_name"]
            reservation.phone_number = data["phone_number"]
            reservation.people_count = people_count
            reservation.holiday = destination
            reservation.save()

            response_data = ReservationResponseSerializer(reservation).data

        return Response(response_data, status=200)

    def post(self, request, *args, **kwargs):
        serializer = ReservationWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            holiday = get_object_or_404(
                Holiday.objects.select_for_update(),
                pk=data["holiday"].pk,
            )

            people_count = data.get("people_count", 1)
            free_slots = holiday.total_capacity - holiday.reserved_people
            if people_count > free_slots:
                return Response(
                    {
                        "code": "NO_FREE_SLOTS",
                        "detail": "Not enough places remain.",
                    },
                    status=409,
                )

            reservation = Reservation.objects.create(
                contact_name=data["contact_name"],
                phone_number=data["phone_number"],
                people_count=people_count,
                holiday=holiday,
            )
            response_data = ReservationResponseSerializer(reservation).data

        return Response(response_data, status=200)


class ReservationDetail(ExamDetail):
    def get(self, request, *args, **kwargs):
        reservation = get_object_or_404(
            Reservation.objects.select_related("holiday__location"),
            pk=kwargs["reservation_id"],
        )
        return Response(ReservationResponseSerializer(reservation).data)

    def delete(self, request, *args, **kwargs):
        with transaction.atomic():
            reservation = get_object_or_404(
                Reservation.objects.select_for_update(),
                pk=kwargs["reservation_id"],
            )

            get_object_or_404(
                Holiday.objects.select_for_update(),
                pk=reservation.holiday_id,
            )

            reservation.delete()

        return Response(True, status=200)


class RouteOptimizerView(APIView):
    def post(self, request):
        serializer = RouteOptimizeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        start_id = data["startLocationId"]
        visit_ids = data["visitLocationIds"]
        return_to_start = data["returnToStart"]
        location_ids = [start_id, *visit_ids]

        transfers = TransferCost.objects.filter(
            from_location_id__in=location_ids,
            to_location_id__in=location_ids,
        )
        costs = {
            (transfer.from_location_id, transfer.to_location_id): transfer.cost
            for transfer in transfers
        }

        try:
            route, total_cost = best_route(
                start_id, visit_ids, costs, return_to_start
            )
        except NoRouteError:
            return Response({"code": "NO_VALID_ROUTE"}, status=422)

        return Response(
            {
                "route": route,
                "totalCost": f"{total_cost:.2f}",
                "returnToStart": return_to_start,
            },
            status=200,
        )
