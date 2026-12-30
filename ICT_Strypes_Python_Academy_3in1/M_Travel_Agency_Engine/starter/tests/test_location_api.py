from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from decimal import Decimal

import pytest
from django.db import connection, connections, IntegrityError, transaction
from rest_framework.test import APIClient

from travel.models import Holiday, Location, Reservation, TransferCost


def make_location(*, city="Plovdiv", country="Bulgaria"):
    return Location.objects.create(
        country=country,
        city=city,
        street="Main",
        number="12",
    )


def holiday_payload(location_obj, **overrides):
    payload = {
        "title": "Weekend trip",
        "startDate": "2027-05-15",
        "duration": 3,
        "price": "349.00",
        "freeSlots": 2,
        "location": location_obj.id,
    }
    payload.update(overrides)
    return payload


def create_holiday(client, location, **overrides):
    response = client.post(
        "/holidays",
        holiday_payload(location, **overrides),
        format="json",
    )
    assert response.status_code == 200, response.content
    return response.json()


@pytest.mark.django_db
def test_locations_follow_original_response_contract():
    c = APIClient()
    created = c.post(
        "/locations",
        {
            "country": "Bulgaria",
            "city": "Plovdiv",
            "street": "Main",
            "number": "10",
            "imageUrl": "https://example.test/map.png",
        },
        format="json",
    )
    assert created.status_code == 200
    assert created.data["city"] == "Plovdiv"
    assert isinstance(c.get("/locations").data, list)
    assert c.delete(f'/locations/{created.data["id"]}').data is True


@pytest.mark.django_db
def test_holiday_create_list_and_detail_response_contract():
    location = make_location()
    client = APIClient()

    holiday = create_holiday(client, location)

    assert holiday["title"] == "Weekend trip"
    assert holiday["freeSlots"] == 2
    assert isinstance(holiday["price"], (int, float))
    assert holiday["location"]["id"] == location.id
    assert holiday["location"]["city"] == "Plovdiv"

    listing = client.get("/holidays")
    assert listing.status_code == 200
    assert isinstance(listing.json(), list)
    assert [item["id"] for item in listing.json()] == [holiday["id"]]

    detail = client.get(f'/holidays/{holiday["id"]}')
    assert detail.status_code == 200
    assert detail.json()["id"] == holiday["id"]


@pytest.mark.django_db
def test_holiday_filters_combine_and_match_location_case_insensitively():
    plovdiv = make_location(city="Plovdiv")
    sofia = make_location(city="Sofia")

    client = APIClient()
    plovdiv_trip = create_holiday(client, plovdiv)
    sofia_trip = create_holiday(client, sofia)
    create_holiday(client, plovdiv, startDate="2027-05-16")
    create_holiday(client, plovdiv, duration=4)

    by_city = client.get(
        "/holidays",
        {
            "location": "PLOVDIV",
            "startDate": "2027-05-15",
            "duration": 3,
        },
    )
    assert [item["id"] for item in by_city.json()] == [plovdiv_trip["id"]]

    by_country = client.get(
        "/holidays",
        {
            "location": "BULGARIA",
            "startDate": "2027-05-15",
            "duration": 3,
        },
    )
    assert [item["id"] for item in by_country.json()] == [
        plovdiv_trip["id"],
        sofia_trip["id"],
    ]


@pytest.mark.django_db
def test_holiday_update_sets_remaining_capacity_with_existing_reservation():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location)

    Reservation.objects.create(
        contact_name="Sample Customer",
        phone_number="+359888123456",
        people_count=3,
        holiday_id=holiday["id"],
    )

    update_data = holiday_payload(
        location,
        title="Extended weekend",
        startDate="2027-05-16",
        duration=4,
        price="399.00",
        freeSlots=5,
    )
    update_data["id"] = holiday["id"]

    response = client.put("/holidays", update_data, format="json")

    assert response.status_code == 200
    assert response.json()["id"] == holiday["id"]
    assert response.json()["title"] == "Extended weekend"
    assert response.json()["freeSlots"] == 5


@pytest.mark.django_db
def test_delete_holiday_without_reservations_returns_true():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location)

    response = client.delete(f'/holidays/{holiday["id"]}')

    assert response.status_code == 200
    assert response.json() is True
    assert client.get(f'/holidays/{holiday["id"]}').status_code == 404


@pytest.mark.django_db
def test_delete_holiday_with_reservation_returns_conflict():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location)

    Reservation.objects.create(
        contact_name="Sample Customer",
        phone_number="+359888123456",
        holiday_id=holiday["id"],
    )

    response = client.delete(f'/holidays/{holiday["id"]}')

    assert response.status_code == 409
    assert response.json()["code"] == "HOLIDAY_HAS_RESERVATIONS"
    assert client.get(f'/holidays/{holiday["id"]}').status_code == 200


@pytest.mark.django_db
def test_delete_location_used_by_holiday_returns_conflict():
    location = make_location()
    client = APIClient()
    create_holiday(client, location)

    response = client.delete(f"/locations/{location.id}")

    assert response.status_code == 409
    assert response.json()["code"] == "LOCATION_IN_USE"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("freeSlots", -1),
        ("duration", 0),
        ("duration", -1),
        ("price", "-1.00"),
        ("startDate", "not-a-date"),
        ("location", 999999),
    ],
    ids=[
        "negative-capacity",
        "zero-duration",
        "negative-duration",
        "negative-price",
        "invalid-date",
        "unknown-location",
    ],
)
def test_create_holiday_rejects_invalid_input(field, value):
    location = make_location()
    client = APIClient()
    payload = holiday_payload(location, **{field: value})

    response = client.post("/holidays", payload, format="json")

    assert response.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("duration", [0, -1])
def test_holiday_update_rejects_duration_below_one(duration):
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location)
    payload = holiday_payload(location, duration=duration)
    payload["id"] = holiday["id"]

    response = client.put("/holidays", payload, format="json")

    assert response.status_code == 400
    assert client.get(f'/holidays/{holiday["id"]}').json()["duration"] == 3


@pytest.mark.django_db
def test_reservation_post_consumes_last_slot_and_rejects_another():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location, freeSlots=1)

    payload = {
        "contactName": "Sample Customer",
        "phoneNumber": "+359888123456",
        "holiday": holiday["id"],
    }

    created = client.post("/reservations", payload, format="json")

    assert created.status_code == 200
    reservation = created.json()
    assert reservation["contactName"] == payload["contactName"]
    assert reservation["phoneNumber"] == payload["phoneNumber"]
    assert reservation["peopleCount"] == 1
    assert reservation["holiday"]["id"] == holiday["id"]
    assert reservation["holiday"]["freeSlots"] == 0

    rejected = client.post("/reservations", payload, format="json")

    assert rejected.status_code == 409
    assert rejected.json()["code"] == "NO_FREE_SLOTS"
    assert Reservation.objects.filter(holiday_id=holiday["id"]).count() == 1


@pytest.mark.django_db
def test_group_reservation_consumes_and_releases_requested_capacity():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location, freeSlots=4)
    payload = {
        "contactName": "Group Customer",
        "phoneNumber": "+359888123456",
        "peopleCount": 3,
        "holiday": holiday["id"],
    }

    created = client.post("/reservations", payload, format="json")

    assert created.status_code == 200
    assert created.json()["peopleCount"] == 3
    assert created.json()["holiday"]["freeSlots"] == 1

    oversized = client.post(
        "/reservations",
        {**payload, "peopleCount": 2},
        format="json",
    )
    invalid_count = client.post(
        "/reservations",
        {**payload, "peopleCount": 0},
        format="json",
    )
    assert oversized.status_code == 409
    assert oversized.json()["code"] == "NO_FREE_SLOTS"
    assert invalid_count.status_code == 400

    reservation_id = created.json()["id"]
    deleted = client.delete(f"/reservations/{reservation_id}")
    assert deleted.status_code == 200
    assert client.get(f'/holidays/{holiday["id"]}').json()["freeSlots"] == 4


@pytest.mark.django_db
def test_reservation_party_size_updates_and_moves_atomically():
    location = make_location()
    client = APIClient()
    source = create_holiday(client, location, freeSlots=4)
    destination = create_holiday(client, location, freeSlots=2)
    reservation = Reservation.objects.create(
        contact_name="Group Customer",
        phone_number="+359888123456",
        people_count=3,
        holiday_id=source["id"],
    )
    payload = {
        "id": reservation.id,
        "contactName": "Group Customer",
        "phoneNumber": "+359888123456",
        "holiday": source["id"],
    }

    unchanged_count = client.put("/reservations", payload, format="json")
    assert unchanged_count.status_code == 200
    assert unchanged_count.json()["peopleCount"] == 3
    assert unchanged_count.json()["holiday"]["freeSlots"] == 1

    too_many = client.put(
        "/reservations",
        {**payload, "peopleCount": 5},
        format="json",
    )
    assert too_many.status_code == 409
    reservation.refresh_from_db()
    assert reservation.people_count == 3
    assert reservation.holiday_id == source["id"]

    move_too_many = client.put(
        "/reservations",
        {**payload, "holiday": destination["id"]},
        format="json",
    )
    assert move_too_many.status_code == 409
    reservation.refresh_from_db()
    assert reservation.holiday_id == source["id"]
    assert reservation.people_count == 3

    moved = client.put(
        "/reservations",
        {
            **payload,
            "holiday": destination["id"],
            "peopleCount": 2,
        },
        format="json",
    )
    assert moved.status_code == 200
    assert moved.json()["peopleCount"] == 2
    assert moved.json()["holiday"]["freeSlots"] == 0
    assert client.get(f'/holidays/{source["id"]}').json()["freeSlots"] == 4


@pytest.mark.django_db
def test_reservation_get_returns_nested_items_in_id_order():
    location = make_location()
    client = APIClient()

    first_holiday = create_holiday(client, location, title="First trip")
    second_holiday = create_holiday(client, location, title="Second trip")

    first_reservation = Reservation.objects.create(
        contact_name="First Customer",
        phone_number="+359888123456",
        holiday_id=second_holiday["id"],
    )
    second_reservation = Reservation.objects.create(
        contact_name="Second Customer",
        phone_number="+359888654321",
        holiday_id=first_holiday["id"],
    )

    response = client.get("/reservations")

    assert response.status_code == 200
    reservations = response.json()
    assert isinstance(reservations, list)
    assert [item["id"] for item in reservations] == [
        first_reservation.id,
        second_reservation.id,
    ]
    assert reservations[0]["contactName"] == "First Customer"
    assert reservations[0]["holiday"]["id"] == second_holiday["id"]
    assert reservations[0]["holiday"]["location"]["id"] == location.id


@pytest.mark.django_db
def test_reservation_detail_returns_nested_reservation():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location)

    reservation = Reservation.objects.create(
        contact_name="Sample Customer",
        phone_number="+359888123456",
        holiday_id=holiday["id"],
    )

    response = client.get(f"/reservations/{reservation.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == reservation.id
    assert data["contactName"] == "Sample Customer"
    assert data["peopleCount"] == 1
    assert data["holiday"]["id"] == holiday["id"]
    assert data["holiday"]["location"]["id"] == location.id
    assert data["holiday"]["freeSlots"] == 1

    missing = client.get(f"/reservations/{reservation.id + 1}")
    assert missing.status_code == 404


@pytest.mark.django_db
def test_reservation_delete_releases_slot_only_once():
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location, freeSlots=2)

    reservation = Reservation.objects.create(
        contact_name="Sample Customer",
        phone_number="+359888123456",
        holiday_id=holiday["id"],
    )

    deleted = client.delete(f'/reservations/{reservation.id}')

    assert deleted.status_code == 200
    assert deleted.json() is True
    assert client.get(f'/holidays/{holiday["id"]}').json()["freeSlots"] == 2

    repeated_delete = client.delete(f'/reservations/{reservation.id}')

    assert repeated_delete.status_code == 404
    assert client.get(f'/holidays/{holiday["id"]}').json()["freeSlots"] == 2


@pytest.mark.django_db
def test_reservation_update_moves_only_to_holiday_with_free_slot():
    location = make_location()
    client = APIClient()

    source = create_holiday(client, location, freeSlots=1)
    destination = create_holiday(client, location, freeSlots=1)
    full = create_holiday(client, location, freeSlots=0)

    reservation = Reservation.objects.create(
        contact_name="Original Customer",
        phone_number="+359888123456",
        holiday_id=source["id"],
    )

    payload = {
        "id": reservation.id,
        "contactName": "Updated Customer",
        "phoneNumber": "+359888123456",
        "holiday": source["id"],
    }

    same_holiday = client.put("/reservations", payload, format="json")
    assert same_holiday.status_code == 200
    assert same_holiday.json()["contactName"] == "Updated Customer"

    payload["holiday"] = full["id"]
    payload["contactName"] = "Should Not Be Saved"
    rejected = client.put("/reservations", payload, format="json")
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "NO_FREE_SLOTS"

    reservation.refresh_from_db()
    assert reservation.holiday_id == source["id"]
    assert reservation.contact_name == "Updated Customer"

    payload["holiday"] = destination["id"]
    payload["contactName"] = "Moved Customer"
    moved = client.put("/reservations", payload, format="json")
    assert moved.status_code == 200
    assert moved.json()["holiday"]["id"] == destination["id"]
    assert moved.json()["holiday"]["freeSlots"] == 0
    assert client.get(f'/holidays/{source["id"]}').json()["freeSlots"] == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_reservations_compete_for_last_slot():
    assert connection.vendor == "postgresql"

    location = make_location()
    holiday = create_holiday(APIClient(), location, freeSlots=1)
    barrier = Barrier(2)

    def reserve():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                backend_pid = cursor.fetchone()[0]

            client = APIClient()
            barrier.wait(timeout=10)
            response = client.post(
                "/reservations",
                {
                    "contactName": "Sample Customer",
                    "phoneNumber": "+359888123456",
                    "holiday": holiday["id"],
                },
                format="json",
            )
            return backend_pid, response.status_code, response.json()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: reserve(), range(2)))

    assert results[0][0] != results[1][0]
    assert sorted(result[1] for result in results) == [200, 409]

    rejected = next(result for result in results if result[1] == 409)
    assert rejected[2]["code"] == "NO_FREE_SLOTS"
    assert Reservation.objects.filter(holiday_id=holiday["id"]).count() == 1

    detail = APIClient().get(f'/holidays/{holiday["id"]}')
    assert detail.json()["freeSlots"] == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_group_reservations_cannot_overbook_capacity():
    assert connection.vendor == "postgresql"

    location = make_location()
    holiday = create_holiday(APIClient(), location, freeSlots=3)
    barrier = Barrier(2)

    def reserve_group():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                backend_pid = cursor.fetchone()[0]

            barrier.wait(timeout=10)
            response = APIClient().post(
                "/reservations",
                {
                    "contactName": "Group Customer",
                    "phoneNumber": "+359888123456",
                    "peopleCount": 2,
                    "holiday": holiday["id"],
                },
                format="json",
            )
            return backend_pid, response.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: reserve_group(), range(2)))

    assert results[0][0] != results[1][0]
    assert sorted(status for _, status in results) == [200, 409]
    assert Reservation.objects.filter(
        holiday_id=holiday["id"],
        people_count=2,
    ).count() == 1

    detail = APIClient().get(f'/holidays/{holiday["id"]}')
    assert detail.json()["freeSlots"] == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_reservation_moves_in_opposite_directions():
    assert connection.vendor == "postgresql"

    location = make_location()
    client = APIClient()
    holiday_a = create_holiday(client, location, freeSlots=2)
    holiday_b = create_holiday(client, location, freeSlots=2)

    reservation_a = Reservation.objects.create(
        contact_name="Customer A",
        phone_number="+359888123456",
        holiday_id=holiday_a["id"],
    )
    reservation_b = Reservation.objects.create(
        contact_name="Customer B",
        phone_number="+359888654321",
        holiday_id=holiday_b["id"],
    )

    barrier = Barrier(2)

    def move(reservation_id, destination_id, contact_name, phone_number):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                backend_pid = cursor.fetchone()[0]

            barrier.wait(timeout=10)
            response = APIClient().put(
                "/reservations",
                {
                    "id": reservation_id,
                    "contactName": contact_name,
                    "phoneNumber": phone_number,
                    "holiday": destination_id,
                },
                format="json",
            )
            return backend_pid, response.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        move_a = executor.submit(
            move, reservation_a.id, holiday_b["id"],
            "Customer A", "+359888123456",
        )
        move_b = executor.submit(
            move, reservation_b.id, holiday_a["id"],
            "Customer B", "+359888654321",
        )
        results = [move_a.result(), move_b.result()]

    assert results[0][0] != results[1][0]
    assert [status for _, status in results] == [200, 200]

    reservation_a.refresh_from_db()
    reservation_b.refresh_from_db()
    assert reservation_a.holiday_id == holiday_b["id"]
    assert reservation_b.holiday_id == holiday_a["id"]
    assert client.get(f'/holidays/{holiday_a["id"]}').json()["freeSlots"] == 1
    assert client.get(f'/holidays/{holiday_b["id"]}').json()["freeSlots"] == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("duration", 0),
        ("price", Decimal("-1.00")),
    ],
    ids=["duration-must-be-positive", "price-must-be-nonnegative"],
)
def test_holiday_database_constraints_reject_invalid_values(field, value):
    location = make_location()
    holiday_data = {
        "title": "Weekend trip",
        "start_date": "2027-05-15",
        "duration": 3,
        "price": Decimal("349.00"),
        "total_capacity": 1,
        "location": location,
    }
    holiday_data[field] = value

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Holiday.objects.create(**holiday_data)


@pytest.mark.django_db
def test_reservation_database_constraint_requires_positive_people_count():
    location = make_location()
    holiday = Holiday.objects.create(
        title="Weekend trip",
        start_date="2027-05-15",
        duration=3,
        price=Decimal("349.00"),
        total_capacity=2,
        location=location,
    )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Reservation.objects.create(
                contact_name="Sample Customer",
                phone_number="+359888123456",
                people_count=0,
                holiday=holiday,
            )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "case",
    ["negative-cost", "self-transfer", "duplicate-directed-pair"],
)
def test_transfer_cost_database_constraints_reject_invalid_values(case):
    source = make_location(city="Sofia")
    destination = make_location(city="Plovdiv")

    if case == "negative-cost":
        transfer_data = {
            "from_location": source,
            "to_location": destination,
            "cost": Decimal("-1.00"),
        }
    elif case == "self-transfer":
        transfer_data = {
            "from_location": source,
            "to_location": source,
            "cost": Decimal("1.00"),
        }
    else:
        transfer_data = {
            "from_location": source,
            "to_location": destination,
            "cost": Decimal("1.00"),
        }
        TransferCost.objects.create(**transfer_data)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            TransferCost.objects.create(**transfer_data)


@pytest.mark.django_db
def test_location_update_uses_id_from_body_and_detail_returns_updated_data():
    location = make_location()
    client = APIClient()

    update_payload = {
        "id": location.id,
        "country": "Bulgaria",
        "city": "Varna",
        "street": "Sea Garden Ave",
        "number": "25",
        "imageUrl": "https://example.test/varna.png",
    }

    updated = client.put("/locations", update_payload, format="json")

    assert updated.status_code == 200
    assert updated.json()["id"] == location.id
    assert updated.json()["city"] == "Varna"
    assert updated.json()["imageUrl"] == update_payload["imageUrl"]

    detail = client.get(f"/locations/{location.id}")

    assert detail.status_code == 200
    assert detail.json()["street"] == "Sea Garden Ave"
    assert detail.json()["number"] == "25"

    missing = client.get(f"/locations/{location.id + 1}")
    assert missing.status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("contactName", ""),
        ("phoneNumber", "not a phone number"),
        ("holiday", 999999),
    ],
    ids=["empty-contact-name", "invalid-phone", "unknown-holiday"],
)
def test_reservation_post_rejects_invalid_fields(field, value):
    location = make_location()
    client = APIClient()
    holiday = create_holiday(client, location)

    payload = {
        "contactName": "Sample Customer",
        "phoneNumber": "+359888123456",
        "holiday": holiday["id"],
    }
    payload[field] = value

    response = client.post("/reservations", payload, format="json")

    assert response.status_code == 400
    assert Reservation.objects.filter(holiday_id=holiday["id"]).count() == 0
