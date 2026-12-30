from decimal import Decimal
from itertools import permutations
from time import perf_counter

from django.core.management import call_command

import pytest
from rest_framework.test import APIClient

from travel.models import Location, TransferCost
from travel.route_optimizer import NoRouteError, best_route
from travel.serializers import RouteOptimizeSerializer


def test_asymmetric_directed_costs():
    costs = {
        (1, 2): Decimal('1'),
        (2, 3): Decimal('1'),
        (3, 1): Decimal('1'),
        (1, 3): Decimal('2'),
        (3, 2): Decimal('2'),
        (2, 1): Decimal('2'),
    }
    route, cost = best_route(1, [2, 3], costs, True)
    assert route == [1, 2, 3, 1] and cost == Decimal('3')


def test_lexicographic_tie_break():
    costs = {
        (i, j): Decimal('1')
        for i in (1, 2, 3)
        for j in (1, 2, 3)
        if i != j
    }
    route, cost = best_route(1, [3, 2], costs, True)
    assert route == [1, 2, 3, 1] and cost == Decimal('3')


def test_unreachable_route():
    with pytest.raises(NoRouteError):
        best_route(1, [2, 3], {(1, 2): Decimal('1')}, True)


@pytest.mark.parametrize('return_to_start', [False, True])
def test_optimizer_matches_exhaustive_permutations(return_to_start):
    costs = {
        (1, 2): Decimal('4'),
        (1, 4): Decimal('2'),
        (2, 1): Decimal('6'),
        (2, 3): Decimal('3'),
        (2, 4): Decimal('1'),
        (3, 1): Decimal('2'),
        (3, 2): Decimal('2'),
        (3, 4): Decimal('4'),
        (4, 1): Decimal('3'),
        (4, 2): Decimal('1'),
        (4, 3): Decimal('6'),
    }
    destinations = [4, 2, 3]
    candidates = []

    for order in permutations(destinations):
        route = (1,) + order + ((1,) if return_to_start else ())
        edges = list(zip(route, route[1:]))

        if all(edge in costs for edge in edges):
            total = sum((costs[edge] for edge in edges), Decimal('0'))
            candidates.append((total, order))

    expected_cost, expected_order = min(candidates)

    route, cost = best_route(1, destinations, costs, return_to_start)

    expected_route = [1, *expected_order]
    if return_to_start:
        expected_route.append(1)

    assert route == expected_route
    assert cost == expected_cost


@pytest.mark.django_db
def test_route_request_validation():
    start = Location.objects.create(
        country='Bulgaria', city='Sofia', street='Main', number='1'
    )
    destination = Location.objects.create(
        country='Bulgaria', city='Plovdiv', street='Main', number='2'
    )

    valid = {
        'startLocationId': start.id,
        'visitLocationIds': [destination.id],
        'returnToStart': True,
    }

    assert RouteOptimizeSerializer(data=valid).is_valid()

    invalid_requests = [
        {**valid, 'visitLocationIds': []},
        {**valid, 'visitLocationIds': [destination.id] * 11},
        {**valid, 'visitLocationIds': [destination.id, destination.id]},
        {**valid, 'visitLocationIds': [start.id]},
        {**valid, 'visitLocationIds': [destination.id + 1000]},
    ]

    for payload in invalid_requests:
        serializer = RouteOptimizeSerializer(data=payload)
        assert not serializer.is_valid(), payload


@pytest.mark.django_db
def test_route_optimize_api():
    start = Location.objects.create(
        country='Bulgaria', city='Sofia', street='Main', number='1'
    )
    first = Location.objects.create(
        country='Bulgaria', city='Plovdiv', street='Main', number='2'
    )
    second = Location.objects.create(
        country='Bulgaria', city='Varna', street='Main', number='3'
    )

    TransferCost.objects.create(
        from_location=start, to_location=second, cost=Decimal('1.00')
    )
    TransferCost.objects.create(
        from_location=second, to_location=first, cost=Decimal('2.00')
    )
    return_edge = TransferCost.objects.create(
        from_location=first, to_location=start, cost=Decimal('3.00')
    )

    client = APIClient()
    payload = {
        'startLocationId': start.id,
        'visitLocationIds': [first.id, second.id],
        'returnToStart': True,
    }

    response = client.post('/routes/optimize', payload, format='json')
    assert response.status_code == 200
    assert response.json() == {
        'route': [start.id, second.id, first.id, start.id],
        'totalCost': '6.00',
        'returnToStart': True,
    }

    no_return = client.post(
        "/routes/optimize",
        {**payload, "returnToStart": False},
        format="json",
    )
    assert no_return.status_code == 200
    assert no_return.json() == {
        "route": [start.id, second.id, first.id],
        "totalCost": "3.00",
        "returnToStart": False,
    }

    invalid_payloads = [
        {**payload, "visitLocationIds": []},
        {**payload, "visitLocationIds": [first.id] * 11},
        {**payload, "visitLocationIds": [first.id, first.id]},
        {**payload, "visitLocationIds": [start.id]},
        {**payload, "visitLocationIds": [first.id + 1000]},
    ]
    for invalid_payload in invalid_payloads:
        response = client.post(
            "/routes/optimize",
            invalid_payload,
            format="json",
        )
        assert response.status_code == 400, response.content

    return_edge.delete()
    missing_route = client.post('/routes/optimize', payload, format='json')
    assert missing_route.status_code == 422
    assert missing_route.json()['code'] == 'NO_VALID_ROUTE'


def test_optimizer_performance_with_ten_destinations():
    locations = range(1, 12)
    costs = {
        (source, destination): Decimal('1.00')
        for source in locations
        for destination in locations
        if source != destination
    }

    started = perf_counter()
    route, cost = best_route(1, list(range(11, 1, -1)), costs, True)
    elapsed = perf_counter() - started

    assert route == list(range(1, 12)) + [1]
    assert cost == Decimal('11.00')
    assert elapsed < 5, f'Route calculation took {elapsed:.2f} seconds'


@pytest.mark.django_db
def test_sample_data_import_is_repeatable_and_preserves_existing_location():
    existing = Location.objects.create(
        country="Greece",
        city="Athens",
        street="Existing street",
        number="10",
    )

    call_command("import_sample_data")
    call_command("import_sample_data")

    assert Location.objects.count() == 7
    assert TransferCost.objects.count() == 30

    existing.refresh_from_db()
    assert existing.city == "Athens"

    sofia = Location.objects.get(city="Sofia", country="Bulgaria")
    plovdiv = Location.objects.get(city="Plovdiv", country="Bulgaria")
    transfer = TransferCost.objects.get(
        from_location=sofia,
        to_location=plovdiv,
    )
    assert transfer.cost == Decimal("14.50")
