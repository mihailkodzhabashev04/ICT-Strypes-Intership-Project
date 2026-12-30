from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from travel.models import Location, TransferCost


@pytest.mark.django_db
def test_import_rejects_differing_location_without_overwriting_it():
    existing = Location.objects.create(
        country='Bulgaria',
        city='Sofia',
        street='Different street',
        number='1',
        image_url='https://example.invalid/sofia.jpg',
    )

    with pytest.raises(CommandError, match='differing fields: street'):
        call_command('import_sample_data')

    existing.refresh_from_db()
    assert existing.street == 'Different street'
    assert Location.objects.count() == 1
    assert TransferCost.objects.count() == 0


@pytest.mark.django_db
def test_import_rejects_ambiguous_location_match():
    for street in ('Vitosha Blvd', 'Another street'):
        Location.objects.create(
            country='Bulgaria',
            city='Sofia',
            street=street,
            number='1',
            image_url='https://example.invalid/sofia.jpg',
        )

    with pytest.raises(
        CommandError,
        match='match multiple database locations',
    ):
        call_command('import_sample_data')

    assert Location.objects.count() == 2
    assert TransferCost.objects.count() == 0


@pytest.mark.django_db
def test_transfer_conflict_rolls_back_locations_created_earlier_in_import():
    sofia = Location.objects.create(
        country='Bulgaria',
        city='Sofia',
        street='Vitosha Blvd',
        number='1',
        image_url='https://example.invalid/sofia.jpg',
    )
    plovdiv = Location.objects.create(
        country='Bulgaria',
        city='Plovdiv',
        street='Main St',
        number='2',
        image_url='https://example.invalid/plovdiv.jpg',
    )
    existing_transfer = TransferCost.objects.create(
        from_location=sofia,
        to_location=plovdiv,
        cost=Decimal('999.00'),
    )

    with pytest.raises(CommandError, match='the CSV specifies 14.50'):
        call_command('import_sample_data')

    assert Location.objects.count() == 2
    assert TransferCost.objects.count() == 1
    existing_transfer.refresh_from_db()
    assert existing_transfer.cost == Decimal('999.00')
