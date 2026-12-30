"""HTTP check for the original Location DTO and status conventions."""

import argparse
import json
from urllib.request import Request, urlopen


def request_json(url, method='GET', payload=None):
    body = json.dumps(payload).encode('utf-8') if payload is not None else None
    request = Request(
        url,
        data=body,
        headers={'Content-Type': 'application/json'},
        method=method,
    )
    with urlopen(request, timeout=8) as response:
        return response.status, json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://127.0.0.1:8080')
    args = parser.parse_args()

    record = {
        'country': 'Bulgaria',
        'city': 'Sofia',
        'street': 'Vitosha',
        'number': '12',
        'imageUrl': 'https://example.test/location.jpg',
    }
    status, created = request_json(
        args.base + '/locations',
        'POST',
        record,
    )
    assert status == 200

    location_id = created['id']
    print('Created location:', location_id)
    _, locations = request_json(args.base + '/locations')
    assert isinstance(locations, list)

    updated = {**record, 'id': location_id, 'city': 'Plovdiv'}
    update_status, _ = request_json(
        args.base + '/locations',
        'PUT',
        updated,
    )
    assert update_status == 200

    detail_url = args.base + '/locations/' + str(location_id)
    _, detail = request_json(detail_url)
    assert detail['city'] == 'Plovdiv'

    delete_status, deleted = request_json(detail_url, 'DELETE')
    assert delete_status == 200 and deleted is True
    print('Original Location contract: PASS')


if __name__ == '__main__':
    main()
