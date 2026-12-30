import csv
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from travel.models import Location, TransferCost


LOCATION_FIELDS = {
    'country',
    'city',
    'street',
    'number',
    'imageUrl',
}
TRANSFER_FIELDS = {
    'from_location_id',
    'to_location_id',
    'cost',
}


def _read_csv_rows(path, required_fields):
    try:
        with path.open(encoding='utf-8-sig', newline='') as csv_file:
            reader = csv.DictReader(csv_file)
            missing_fields = required_fields - set(reader.fieldnames or ())
            if missing_fields:
                raise CommandError(
                    f'{path.name} is missing columns: '
                    f'{", ".join(sorted(missing_fields))}.'
                )
            return list(reader)
    except OSError as exc:
        raise CommandError(f'Could not read {path}: {exc}') from exc


def _parse_id(value, filename, row_number, field):
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise CommandError(
            f'{filename} row {row_number}: {field} must be a positive integer.'
        ) from exc
    if parsed <= 0:
        raise CommandError(
            f'{filename} row {row_number}: {field} must be a positive integer.'
        )
    return parsed


def _parse_cost(value, row_number):
    try:
        cost = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CommandError(
            f'transfer_costs.csv row {row_number}: cost must be a decimal.'
        ) from exc
    if not cost.is_finite() or cost < 0 or cost.as_tuple().exponent < -2:
        raise CommandError(
            f'transfer_costs.csv row {row_number}: cost must be a nonnegative '
            'amount with at most two decimal places.'
        )
    if cost >= Decimal('10000000000'):
        raise CommandError(
            f'transfer_costs.csv row {row_number}: cost exceeds the supported '
            'maximum.'
        )
    return cost


class Command(BaseCommand):
    help = (
        'Import both sample CSVs atomically; identical data is skipped and '
        'conflicts abort.'
    )

    def handle(self, *args, **options):
        data_dir = settings.BASE_DIR.parent / 'data'
        locations = self._parse_locations(data_dir / 'sample_locations.csv')
        transfers = self._parse_transfers(
            data_dir / 'transfer_costs.csv',
            locations,
        )

        with transaction.atomic():
            location_map, locations_added = self._import_locations(locations)
            transfers_added = self._import_transfers(transfers, location_map)

        self.stdout.write(
            self.style.SUCCESS(
                f'Sample data imported: {locations_added} locations and '
                f'{transfers_added} directed transfer costs added.'
            )
        )

    def _parse_locations(self, path):
        rows = _read_csv_rows(path, LOCATION_FIELDS | {'id'})
        parsed = []
        seen_ids = set()
        seen_names = set()
        for row_number, row in enumerate(rows, start=2):
            source_id = _parse_id(row.get('id'), path.name, row_number, 'id')
            if source_id in seen_ids:
                raise CommandError(
                    f'{path.name} row {row_number}: duplicate CSV location ID '
                    f'{source_id}.'
                )
            seen_ids.add(source_id)

            values = {
                'country': row.get('country'),
                'city': row.get('city'),
                'street': row.get('street'),
                'number': row.get('number'),
                'image_url': row.get('imageUrl'),
            }
            if any(
                value is None or not value.strip()
                for value in values.values()
            ):
                raise CommandError(
                    f'{path.name} row {row_number}: location fields cannot be '
                    'empty.'
                )

            natural_key = (
                values['city'].casefold(),
                values['country'].casefold(),
            )
            if natural_key in seen_names:
                raise CommandError(
                    f'{path.name} row {row_number}: duplicate city '
                    'and country '
                    f'for {values["city"]}, {values["country"]}.'
                )
            seen_names.add(natural_key)
            parsed.append((source_id, values, row_number))
        return parsed

    def _parse_transfers(self, path, locations):
        rows = _read_csv_rows(path, TRANSFER_FIELDS)
        known_location_ids = {source_id for source_id, _, _ in locations}
        parsed = []
        seen_pairs = set()
        for row_number, row in enumerate(rows, start=2):
            source_id = _parse_id(
                row.get('from_location_id'),
                path.name,
                row_number,
                'from_location_id',
            )
            destination_id = _parse_id(
                row.get('to_location_id'),
                path.name,
                row_number,
                'to_location_id',
            )
            pair = (source_id, destination_id)
            if (
                source_id not in known_location_ids
                or destination_id not in known_location_ids
            ):
                raise CommandError(
                    f'{path.name} row {row_number}: transfer references a CSV '
                    'location ID that is not present in sample_locations.csv.'
                )
            if source_id == destination_id:
                raise CommandError(
                    f'{path.name} row {row_number}: '
                    'self-transfers are not allowed.'
                )
            if pair in seen_pairs:
                raise CommandError(
                    f'{path.name} row {row_number}: duplicate '
                    'directed transfer '
                    f'{source_id} -> {destination_id}.'
                )
            seen_pairs.add(pair)
            parsed.append(
                (
                    source_id,
                    destination_id,
                    _parse_cost(row.get('cost'), row_number),
                    row_number,
                )
            )
        return parsed

    def _import_locations(self, locations):
        location_map = {}
        added = 0
        for source_id, values, row_number in locations:
            matches = list(
                Location.objects.filter(
                    city__iexact=values['city'],
                    country__iexact=values['country'],
                ).order_by('pk')[:2]
            )
            if len(matches) > 1:
                raise CommandError(
                    f'sample_locations.csv row {row_number}: city and country '
                    f'match multiple database locations: {values["city"]}, '
                    f'{values["country"]}.'
                )
            if matches:
                location = matches[0]
                differing_fields = [
                    field
                    for field, expected in values.items()
                    if getattr(location, field) != expected
                ]
                if differing_fields:
                    raise CommandError(
                        f'sample_locations.csv row {row_number}: existing '
                        f'location {location.pk} conflicts; differing fields: '
                        f'{", ".join(differing_fields)}.'
                    )
            else:
                location = Location.objects.create(**values)
                added += 1
            location_map[source_id] = location
        return location_map, added

    def _import_transfers(self, transfers, location_map):
        added = 0
        for source_id, destination_id, cost, row_number in transfers:
            source = location_map[source_id]
            destination = location_map[destination_id]
            matches = list(
                TransferCost.objects.filter(
                    from_location=source,
                    to_location=destination,
                ).order_by('pk')[:2]
            )
            if len(matches) > 1:
                raise CommandError(
                    f'transfer_costs.csv row {row_number}: directed transfer '
                    f'{source_id} -> {destination_id} matches '
                    'multiple database '
                    'records.'
                )
            if matches:
                if matches[0].cost != cost:
                    raise CommandError(
                        f'transfer_costs.csv row {row_number}: '
                        'existing directed '
                        f'transfer {source_id} -> {destination_id} has cost '
                        f'{matches[0].cost}, but the CSV specifies {cost}.'
                    )
            else:
                TransferCost.objects.create(
                    from_location=source,
                    to_location=destination,
                    cost=cost,
                )
                added += 1
        return added
