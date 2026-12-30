import pytest
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_register_login_and_reject_bad_password():
    client = APIClient()
    response = client.post('/api/v1/auth/register',
                           {
                               'username': 'testalice',
                               'email': 'alice@example.test',
                               'password': 'TestPassword123!',
                           },
                           format='json')
    assert response.status_code == 201
    assert 'password' not in response.data
    response = client.post('/api/v1/auth/login',
                           {
                               'username': 'testalice',
                               'password': 'TestPassword123!',
                           },
                           format='json')
    assert response.status_code == 200 and response.data['token']
    bad = client.post('/api/v1/auth/login',
                      {'username': 'testalice',
                       'password': 'wrongpass'},
                      format='json')
    assert bad.status_code == 401
    assert bad.data == {'code': 'INVALID_CREDENTIALS',
                        'detail': 'Invalid username or password.'}


@pytest.mark.django_db
@pytest.mark.parametrize('path,payload,field', [
    ('register', {'username': 'ab', 'email': 'bad',
     'password': 'short'}, 'username'),
    ('register', {'username': 'validname', 'email': 'bad',
     'password': 'longpassword'}, 'email'),
    ('login', {'username': 'validname'}, 'password'),
    ('login', {'username': '', 'password': 'longpassword'}, 'username'),
])
def test_auth_validation_errors_use_error_envelope(path, payload, field):
    response = APIClient().post(f'/api/v1/auth/{path}', payload, format='json')

    assert response.status_code == 400
    assert set(response.data) == {'code', 'detail'}
    assert response.data['code'] == 'INVALID_INPUT'
    assert isinstance(response.data['detail'], str)
    assert field in response.data['detail']
    if path == 'register' and field == 'username':
        assert all(name in response.data['detail']
                   for name in ('username', 'email', 'password'))


@pytest.mark.django_db
def test_duplicate_registration_error_uses_error_envelope():
    client = APIClient()
    payload = {'username': 'existing',
               'email': 'user@example.test', 'password': 'longpassword'}
    assert client.post('/api/v1/auth/register', payload,
                       format='json').status_code == 201

    response = client.post('/api/v1/auth/register', payload, format='json')

    assert response.status_code == 400
    assert set(response.data) == {'code', 'detail'}
    assert response.data['code'] == 'INVALID_INPUT'
    assert 'Username already exists.' in response.data['detail']
