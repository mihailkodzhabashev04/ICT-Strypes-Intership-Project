"""Acceptance checks: these SHOULD fail until the candidate \
implements endpoints."""
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from pastes.models import Paste, AuditEvent, Comment, CommentCreationEvent
from datetime import timedelta
from django.utils import timezone
from datetime import timezone as datetime_timezone
from unittest.mock import patch
from datetime import datetime
from uuid import uuid4


def assert_error(response, status, code):
    assert response.status_code == status
    assert set(response.json()) == {'code', 'detail'}
    assert response.json()['code'] == code
    assert isinstance(response.json()['detail'], str)
    assert response.json()['detail']


@pytest.mark.django_db
def test_explicit_endpoint_errors_use_error_envelope():
    user = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(author=user, title='Example', content='Text')
    client = APIClient()

    assert_error(client.get('/api/v1/pastes?page=0'),
                 400, 'INVALID_PAGINATION')
    assert_error(client.get(f'/api/v1/pastes/{uuid4()}'), 404, 'NOT_FOUND')
    assert_error(client.post('/api/v1/pastes', {}, format='json'),
                 401, 'AUTHENTICATION_REQUIRED')

    client.force_authenticate(user=user)
    response = client.post('/api/v1/pastes', {}, format='json')
    assert_error(response, 400, 'INVALID_INPUT')
    assert (
        'title' in response.data['detail']
        and 'content' in response.data['detail']
    )
    assert 'ErrorDetail' not in response.data['detail']
    assert_error(
        client.patch(
            f'/api/v1/pastes/{paste.id}', {'author': 1}, format='json'
        ),
        400,
        'INVALID_INPUT',
    )
    assert_error(
        client.post(
            f'/api/v1/pastes/{paste.id}/comments', {}, format='json'
        ),
        400,
        'INVALID_INPUT',
    )
    assert_error(client.get('/api/v1/analytics/daily'),
                 400, 'INVALID_DATE_RANGE')
    assert_error(client.delete('/api/v1/comments/99999'), 404, 'NOT_FOUND')


@pytest.mark.django_db
def test_framework_errors_use_error_envelope():
    client = APIClient()
    assert_error(client.get('/api/v1/auth/login'), 405, 'METHOD_NOT_ALLOWED')
    assert_error(
        client.post(
            '/api/v1/auth/login',
            '{"username":',
            content_type='application/json',
        ),
        400,
        'INVALID_INPUT',
    )
    assert_error(
        client.post(
            '/api/v1/auth/login', 'data', content_type='text/plain'
        ),
        415,
        'UNSUPPORTED_MEDIA_TYPE',
    )
    client.credentials(HTTP_AUTHORIZATION='Token')
    assert_error(client.get('/api/v1/pastes'), 401, 'AUTHENTICATION_REQUIRED')


def test_unmatched_api_route_uses_error_envelope():
    assert_error(APIClient().get(
        '/api/v1/pastes/not-a-uuid'), 404, 'NOT_FOUND')
    assert_error(APIClient().post('/api/v1/unknown'), 404, 'NOT_FOUND')


@pytest.mark.django_db
def test_private_paste_is_hidden_from_another_user():
    owner = get_user_model().objects.create_user(
        username='owner', password='password123!')
    stranger = get_user_model().objects.create_user(
        username='stranger', password='password123!')
    paste = Paste.objects.create(
        author=owner,
        title='Sensitive',
        content='Do not disclose',
        visibility='PRIVATE',
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION='Token ' +
                       Token.objects.create(user=stranger).key)
    r = client.get(f'/api/v1/pastes/{paste.id}')
    assert r.status_code == 404
    assert 'Do not disclose' not in str(r.content)


@pytest.mark.django_db
@pytest.mark.parametrize('visibility', ['PUBLIC', 'UNLISTED'])
def test_guest_can_read_public_and_unlisted_by_link(visibility):
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner,
        title='Example',
        content='Visible text',
        visibility=visibility,
    )

    response = APIClient().get(f'/api/v1/pastes/{paste.id}')

    assert response.status_code == 200
    assert response.data['content'] == 'Visible text'


@pytest.mark.django_db
def test_author_cannot_read_expired_paste():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner,
        title='Expired',
        content='Old text',
        visibility='PUBLIC',
        expires_at=timezone.now() - timedelta(seconds=1),
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.get(f'/api/v1/pastes/{paste.id}')

    assert response.status_code == 404


@pytest.mark.django_db
def test_author_can_read_private_paste():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner,
        title='Private',
        content='My text',
        visibility='PRIVATE',
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.get(f'/api/v1/pastes/{paste.id}')

    assert response.status_code == 200
    assert response.data['content'] == 'My text'


@pytest.mark.django_db
def test_public_list_excludes_unlisted_private_and_expired():
    owner = get_user_model().objects.create_user(username='owner')
    public = Paste.objects.create(
        author=owner, title='Public', content='Shown', visibility='PUBLIC'
    )
    Paste.objects.create(
        author=owner, title='Unlisted', content='Hidden', visibility='UNLISTED'
    )
    Paste.objects.create(
        author=owner, title='Private', content='Hidden', visibility='PRIVATE'
    )
    Paste.objects.create(
        author=owner,
        title='Expired public',
        content='Hidden',
        visibility='PUBLIC',
        expires_at=timezone.now() - timedelta(seconds=1),
    )

    response = APIClient().get('/api/v1/pastes')

    assert response.status_code == 200
    assert response.data['count'] == 1
    assert [item['id']
            for item in response.data['results']] == [str(public.id)]


@pytest.mark.django_db
def test_mine_lists_only_own_non_expired_pastes():
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')

    own = [
        Paste.objects.create(
            author=owner,
            title=visibility,
            content='Text',
            visibility=visibility,
        )
        for visibility in ['PUBLIC', 'UNLISTED', 'PRIVATE']
    ]
    Paste.objects.create(
        author=owner, title='Expired', content='Text', visibility='PUBLIC',
        expires_at=timezone.now() - timedelta(seconds=1),
    )
    Paste.objects.create(
        author=other, title='Other', content='Text', visibility='PUBLIC'
    )

    client = APIClient()
    client.force_authenticate(user=owner)
    response = client.get('/api/v1/pastes?mine=true')

    assert response.status_code == 200
    assert response.data['count'] == 3
    assert {item['id'] for item in response.data['results']} == {
        str(paste.id) for paste in own
    }


@pytest.mark.django_db
@pytest.mark.parametrize('query', [
    'page=0',
    'page=abc',
    'page_size=0',
    'page_size=51',
])
def test_invalid_pagination_returns_400(query):
    response = APIClient().get(f'/api/v1/pastes?{query}')

    assert response.status_code == 400
    assert response.data['code'] == 'INVALID_PAGINATION'


@pytest.mark.django_db
def test_mine_requires_authentication():
    response = APIClient().get('/api/v1/pastes?mine=true')

    assert response.status_code == 401
    assert response.data['code'] == 'AUTHENTICATION_REQUIRED'


@pytest.mark.django_db
def test_search_and_pagination():
    owner = get_user_model().objects.create_user(username='owner')
    first = Paste.objects.create(
        author=owner, title='Python notes', content='Text', visibility='PUBLIC'
    )
    second = Paste.objects.create(
        author=owner, title='PYTHON guide', content='Text', visibility='PUBLIC'
    )
    Paste.objects.create(
        author=owner, title='Other', content='Text', visibility='PUBLIC'
    )

    client = APIClient()
    page1 = client.get('/api/v1/pastes?q=python&page_size=1&page=1')
    page2 = client.get('/api/v1/pastes?q=python&page_size=1&page=2')
    page3 = client.get('/api/v1/pastes?q=python&page_size=1&page=3')

    assert all(response.status_code ==
               200 for response in [page1, page2, page3])
    assert page1.data['count'] == 2
    assert {
        page1.data['results'][0]['id'],
        page2.data['results'][0]['id'],
    } == {
        str(first.id), str(second.id)
    }
    assert page3.data['page'] == 3
    assert page3.data['results'] == []


@pytest.mark.django_db
def test_create_paste_creates_audit_event():
    owner = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.post('/api/v1/pastes', {
        'title': 'My paste',
        'content': 'Hello',
        'visibility': 'PRIVATE',
    }, format='json')

    assert response.status_code == 201
    paste = Paste.objects.get(pk=response.data['id'])
    assert paste.author == owner

    events = AuditEvent.objects.filter(paste_uuid=paste.id)
    assert events.count() == 1
    assert events.get().action == AuditEvent.Action.CREATED
    assert events.get().actor == owner


@pytest.mark.django_db
def test_demo_seed_records_one_creation_event_per_new_paste():
    call_command('seed_pastevault_demo')
    call_command('seed_pastevault_demo')

    pastes = Paste.objects.all()
    assert pastes.count() == 3
    assert AuditEvent.objects.count() == 3
    for paste in pastes:
        event = AuditEvent.objects.get(paste_uuid=paste.id)
        assert event.actor_id == paste.author_id
        assert event.action == AuditEvent.Action.CREATED


@pytest.mark.django_db
def test_demo_seed_rolls_back_paste_when_audit_fails():
    with patch('pastes.models.AuditEvent.objects.create',
               side_effect=RuntimeError('audit failed')):
        with pytest.raises(RuntimeError, match='audit failed'):
            call_command('seed_pastevault_demo')

    assert not Paste.objects.exists()
    assert not AuditEvent.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize('field,value', [
    ('author', 123),
    ('author_id', 123),
    ('id', '00000000-0000-0000-0000-000000000001'),
    ('created_at', '2026-01-01T00:00:00Z'),
])
def test_create_rejects_server_controlled_fields(field, value):
    owner = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=owner)

    data = {'title': 'Example', 'content': 'Text', field: value}
    response = client.post('/api/v1/pastes', data, format='json')

    assert response.status_code == 400
    assert response.data['code'] == 'INVALID_INPUT'
    assert not Paste.objects.exists()
    assert not AuditEvent.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize('expires_at', [
    '2000-01-01T12:00:00Z',  # минала дата
    '2099-01-01T12:00:00',   # без часова зона
])
def test_create_rejects_invalid_expiration(expires_at):
    owner = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.post('/api/v1/pastes', {
        'title': 'Example',
        'content': 'Text',
        'expires_at': expires_at,
    }, format='json')

    assert response.status_code == 400
    assert not Paste.objects.exists()
    assert not AuditEvent.objects.exists()


@pytest.mark.django_db
def test_create_accepts_expiration_with_timezone():
    owner = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=owner)

    expires_at = (timezone.now() + timedelta(days=1)).astimezone(
        datetime_timezone(timedelta(hours=2))
    )
    response = client.post('/api/v1/pastes', {
        'title': 'Example',
        'content': 'Text',
        'expires_at': expires_at.isoformat(),
    }, format='json')

    assert response.status_code == 201
    paste = Paste.objects.get(pk=response.data['id'])
    assert paste.expires_at == expires_at
    assert response.data['expires_at'].endswith('Z')


@pytest.mark.django_db
def test_create_rolls_back_when_audit_fails():
    owner = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=owner)

    with patch('pastes.services.AuditEvent.objects.create',
               side_effect=RuntimeError('audit failed')):
        with pytest.raises(RuntimeError, match='audit failed'):
            client.post('/api/v1/pastes', {
                'title': 'Example',
                'content': 'Text',
            }, format='json')

    assert not Paste.objects.exists()
    assert not AuditEvent.objects.exists()


@pytest.mark.django_db
def test_author_updates_paste_and_creates_audit_event():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Old', content='Text', visibility='PRIVATE'
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.patch(
        f'/api/v1/pastes/{paste.id}', {'title': 'New'}, format='json'
    )

    assert response.status_code == 200
    paste.refresh_from_db()
    assert paste.title == 'New'
    event = AuditEvent.objects.get(paste_uuid=paste.id)
    assert event.action == AuditEvent.Action.UPDATED
    assert event.actor == owner


@pytest.mark.django_db
@pytest.mark.parametrize('visibility,expected_status', [
    ('PUBLIC', 403),
    ('UNLISTED', 403),
    ('PRIVATE', 404),
])
def test_other_user_cannot_update_paste(visibility, expected_status):
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')
    paste = Paste.objects.create(
        author=owner, title='Original', content='Text', visibility=visibility
    )
    client = APIClient()
    client.force_authenticate(user=other)

    response = client.patch(
        f'/api/v1/pastes/{paste.id}', {'title': 'Changed'}, format='json'
    )

    assert_error(response, expected_status,
                 'FORBIDDEN' if expected_status == 403 else 'NOT_FOUND')
    paste.refresh_from_db()
    assert paste.title == 'Original'
    assert not AuditEvent.objects.filter(paste_uuid=paste.id).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('field,value', [
    ('author', 123),
    ('author_id', 123),
    ('id', '00000000-0000-0000-0000-000000000001'),
    ('created_at', '2026-01-01T00:00:00Z'),
])
def test_update_rejects_server_controlled_fields(field, value):
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Original', content='Text', visibility='PRIVATE'
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.patch(
        f'/api/v1/pastes/{paste.id}',
        {'title': 'Changed', field: value},
        format='json',
    )

    assert response.status_code == 400
    paste.refresh_from_db()
    assert paste.title == 'Original'
    assert not AuditEvent.objects.filter(paste_uuid=paste.id).exists()


@pytest.mark.django_db
def test_update_rolls_back_when_audit_fails():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Original', content='Text', visibility='PRIVATE'
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    with patch('pastes.services.AuditEvent.objects.create',
               side_effect=RuntimeError('audit failed')):
        with pytest.raises(RuntimeError, match='audit failed'):
            client.patch(
                f'/api/v1/pastes/{paste.id}',
                {'title': 'Changed'},
                format='json',
            )

    paste.refresh_from_db()
    assert paste.title == 'Original'
    assert not AuditEvent.objects.filter(paste_uuid=paste.id).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('expired', [False, True])
def test_author_deletes_paste_and_preserves_audit(expired):
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner,
        title='Example',
        content='Text',
        visibility='PRIVATE',
        expires_at=timezone.now() - timedelta(seconds=1) if expired else None,
    )
    paste_id = paste.id
    AuditEvent.objects.create(
        actor=owner, paste_uuid=paste_id, action=AuditEvent.Action.CREATED
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.delete(f'/api/v1/pastes/{paste_id}')

    assert response.status_code == 204
    assert not Paste.objects.filter(pk=paste_id).exists()
    events = AuditEvent.objects.filter(paste_uuid=paste_id)
    assert events.count() == 2
    assert events.filter(action=AuditEvent.Action.CREATED).count() == 1
    assert events.filter(action=AuditEvent.Action.DELETED,
                         actor=owner).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize('visibility,expired,expected_status', [
    ('PUBLIC', False, 403),
    ('UNLISTED', False, 403),
    ('PRIVATE', False, 404),
    ('PUBLIC', True, 404),
])
def test_other_user_cannot_delete_paste(visibility, expired, expected_status):
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')
    paste = Paste.objects.create(
        author=owner,
        title='Example',
        content='Text',
        visibility=visibility,
        expires_at=timezone.now() - timedelta(seconds=1) if expired else None,
    )
    client = APIClient()
    client.force_authenticate(user=other)

    response = client.delete(f'/api/v1/pastes/{paste.id}')

    assert response.status_code == expected_status
    assert Paste.objects.filter(pk=paste.id).exists()
    assert not AuditEvent.objects.filter(paste_uuid=paste.id).exists()


@pytest.mark.django_db
def test_delete_rolls_back_when_audit_fails():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Example', content='Text', visibility='PRIVATE'
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    with patch('pastes.services.AuditEvent.objects.create',
               side_effect=RuntimeError('audit failed')):
        with pytest.raises(RuntimeError, match='audit failed'):
            client.delete(f'/api/v1/pastes/{paste.id}')

    assert Paste.objects.filter(pk=paste.id).exists()
    assert not AuditEvent.objects.filter(paste_uuid=paste.id).exists()


@pytest.mark.django_db
def test_create_comment_preserves_creation_event():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Example', content='Text', visibility='PRIVATE'
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.post(
        f'/api/v1/pastes/{paste.id}/comments',
        {'body': 'My comment'},
        format='json',
    )

    assert response.status_code == 201
    comment = Comment.objects.get(pk=response.data['id'])
    assert comment.author == owner
    assert comment.paste == paste
    events = CommentCreationEvent.objects.filter(
        comment_id_snapshot=comment.id)
    assert events.count() == 1
    assert events.get().actor == owner


@pytest.mark.django_db
@pytest.mark.parametrize('visibility,expired', [
    ('PRIVATE', False),
    ('PUBLIC', True),
    ('UNLISTED', True),
])
def test_cannot_comment_on_hidden_or_expired_paste(visibility, expired):
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')
    paste = Paste.objects.create(
        author=owner,
        title='Example',
        content='Text',
        visibility=visibility,
        expires_at=timezone.now() - timedelta(seconds=1) if expired else None,
    )
    client = APIClient()
    client.force_authenticate(user=other)

    response = client.post(
        f'/api/v1/pastes/{paste.id}/comments',
        {'body': 'Comment'},
        format='json',
    )

    assert response.status_code == 404
    assert not Comment.objects.exists()
    assert not CommentCreationEvent.objects.exists()


@pytest.mark.django_db
def test_comment_creation_rolls_back_when_event_fails():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Example', content='Text', visibility='PUBLIC'
    )
    client = APIClient()
    client.force_authenticate(user=owner)

    with patch('pastes.services.CommentCreationEvent.objects.create',
               side_effect=RuntimeError('event failed')):
        with pytest.raises(RuntimeError, match='event failed'):
            client.post(
                f'/api/v1/pastes/{paste.id}/comments',
                {'body': 'Comment'},
                format='json',
            )

    assert not Comment.objects.exists()
    assert not CommentCreationEvent.objects.exists()


@pytest.mark.django_db
def test_guest_can_list_comments_on_public_paste():
    owner = get_user_model().objects.create_user(username='owner')
    paste = Paste.objects.create(
        author=owner, title='Example', content='Text', visibility='PUBLIC'
    )
    comment = Comment.objects.create(paste=paste, author=owner, body='Hello')

    response = APIClient().get(f'/api/v1/pastes/{paste.id}/comments')

    assert response.status_code == 200
    assert len(response.data) == 1
    assert response.data[0]['id'] == comment.id
    assert response.data[0]['body'] == 'Hello'


@pytest.mark.django_db
@pytest.mark.parametrize('visibility,expired', [
    ('PRIVATE', False),
    ('PUBLIC', True),
    ('UNLISTED', True),
])
def test_cannot_list_comments_on_hidden_or_expired_paste(visibility, expired):
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')
    paste = Paste.objects.create(
        author=owner,
        title='Example',
        content='Text',
        visibility=visibility,
        expires_at=timezone.now() - timedelta(seconds=1) if expired else None,
    )
    Comment.objects.create(paste=paste, author=owner, body='Secret comment')
    client = APIClient()
    client.force_authenticate(user=other)

    response = client.get(f'/api/v1/pastes/{paste.id}/comments')

    assert response.status_code == 404
    assert 'Secret comment' not in str(response.content)


@pytest.mark.django_db
@pytest.mark.parametrize('role', ['comment_author', 'paste_author'])
def test_author_can_delete_comment_and_preserve_event(role):
    paste_author = get_user_model().objects.create_user(
        username='paste_author'
    )
    comment_author = get_user_model().objects.create_user(
        username='comment_author'
    )
    paste = Paste.objects.create(
        author=paste_author,
        title='Example',
        content='Text',
        visibility='PUBLIC',
    )
    comment = Comment.objects.create(
        paste=paste, author=comment_author, body='Hello'
    )
    comment_id = comment.id
    event = CommentCreationEvent.objects.create(
        actor=comment_author,
        comment_id_snapshot=comment_id,
        created_at=comment.created_at,
    )

    client = APIClient()
    client.force_authenticate(
        user=comment_author if role == 'comment_author' else paste_author
    )
    response = client.delete(f'/api/v1/comments/{comment_id}')

    assert response.status_code == 204
    assert not Comment.objects.filter(pk=comment_id).exists()
    assert CommentCreationEvent.objects.filter(pk=event.pk).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('visibility,expired,expected_status', [
    ('PUBLIC', False, 403),
    ('PRIVATE', False, 404),
    ('PUBLIC', True, 404),
])
def test_other_user_cannot_delete_comment(
    visibility, expired, expected_status
):
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')
    paste = Paste.objects.create(
        author=owner,
        title='Example',
        content='Text',
        visibility=visibility,
        expires_at=timezone.now() - timedelta(seconds=1) if expired else None,
    )
    comment = Comment.objects.create(paste=paste, author=owner, body='Hello')
    client = APIClient()
    client.force_authenticate(user=other)

    response = client.delete(f'/api/v1/comments/{comment.id}')

    assert response.status_code == expected_status
    assert Comment.objects.filter(pk=comment.id).exists()


@pytest.mark.django_db
def test_daily_report_includes_history_and_zero_days():
    owner = get_user_model().objects.create_user(username='owner')
    other = get_user_model().objects.create_user(username='other')

    first = AuditEvent.objects.create(
        actor=owner, paste_uuid=uuid4(), action=AuditEvent.Action.CREATED
    )
    AuditEvent.objects.filter(pk=first.pk).update(
        created_at=datetime(2026, 11, 1, 12, tzinfo=datetime_timezone.utc)
    )
    last = AuditEvent.objects.create(
        actor=owner, paste_uuid=uuid4(), action=AuditEvent.Action.CREATED
    )
    AuditEvent.objects.filter(pk=last.pk).update(
        created_at=datetime(2026, 11, 3, 12, tzinfo=datetime_timezone.utc)
    )

    CommentCreationEvent.objects.create(
        actor=owner,
        comment_id_snapshot=123,
        created_at=datetime(
            2026, 11, 2, 1, tzinfo=datetime_timezone(timedelta(hours=2))
        ),
    )
    other_event = AuditEvent.objects.create(
        actor=other, paste_uuid=uuid4(), action=AuditEvent.Action.CREATED
    )
    AuditEvent.objects.filter(pk=other_event.pk).update(
        created_at=datetime(2026, 11, 1, 12, tzinfo=datetime_timezone.utc)
    )

    client = APIClient()
    client.force_authenticate(user=owner)
    response = client.get(
        '/api/v1/analytics/daily?from=2026-11-01&to=2026-11-03')

    assert response.status_code == 200
    assert response.data == {
        'from': '2026-11-01',
        'to': '2026-11-03',
        'timezone': 'UTC',
        'days': [
            {'date': '2026-11-01', 'pastes_created': 1, 'comments_created': 1},
            {'date': '2026-11-02', 'pastes_created': 0, 'comments_created': 0},
            {'date': '2026-11-03', 'pastes_created': 1, 'comments_created': 0},
        ],
    }


@pytest.mark.django_db
@pytest.mark.parametrize('query', [
    '',
    'from=2026-02-30&to=2026-03-01',
    'from=2026-03-02&to=2026-03-01',
    'from=2026-01-01&to=2026-02-01',
])
def test_daily_report_rejects_invalid_range(query):
    user = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.get(f'/api/v1/analytics/daily?{query}')

    assert response.status_code == 400
    assert response.data['code'] == 'INVALID_DATE_RANGE'


@pytest.mark.django_db
def test_daily_report_accepts_31_days_with_two_queries(
    django_assert_num_queries,
):
    user = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=user)

    with django_assert_num_queries(2):
        response = client.get(
            '/api/v1/analytics/daily?from=2026-01-01&to=2026-01-31'
        )

    assert response.status_code == 200
    assert len(response.data['days']) == 31
    assert response.data['days'][0]['date'] == '2026-01-01'
    assert response.data['days'][-1]['date'] == '2026-01-31'


@pytest.mark.django_db
def test_daily_report_keeps_history_after_paste_deletion():
    owner = get_user_model().objects.create_user(username='owner')
    client = APIClient()
    client.force_authenticate(user=owner)

    paste_response = client.post('/api/v1/pastes', {
        'title': 'Example', 'content': 'Text', 'visibility': 'PUBLIC',
    }, format='json')
    assert paste_response.status_code == 201
    paste_id = paste_response.data['id']

    comment_response = client.post(
        f'/api/v1/pastes/{paste_id}/comments',
        {'body': 'Hello'},
        format='json',
    )
    assert comment_response.status_code == 201
    comment_id = comment_response.data['id']

    paste_event = AuditEvent.objects.get(
        paste_uuid=paste_id, action=AuditEvent.Action.CREATED
    )
    comment_event = CommentCreationEvent.objects.get(
        comment_id_snapshot=comment_id)
    dates = [
        event.created_at.astimezone(datetime_timezone.utc).date()
        for event in (paste_event, comment_event)
    ]

    assert client.delete(f'/api/v1/pastes/{paste_id}').status_code == 204
    assert not Comment.objects.filter(pk=comment_id).exists()

    response = client.get(
        f'/api/v1/analytics/daily?from={min(dates)}&to={max(dates)}'
    )

    assert response.status_code == 200
    assert sum(day['pastes_created'] for day in response.data['days']) == 1
    assert sum(day['comments_created'] for day in response.data['days']) == 1


@pytest.mark.django_db
def test_delete_comment_rolls_back_if_event_state_is_touched():
    paste_author = get_user_model().objects.create_user(
        username='paste_author'
    )
    comment_author = get_user_model().objects.create_user(
        username='comment_author'
    )
    paste = Paste.objects.create(
        author=paste_author,
        title='Example',
        content='Text',
        visibility='PUBLIC',
    )
    comment = Comment.objects.create(
        paste=paste, author=comment_author, body='Hello'
    )
    CommentCreationEvent.objects.create(
        actor=comment_author,
        comment_id_snapshot=comment.id,
        created_at=comment.created_at,
    )

    client = APIClient()
    client.force_authenticate(user=paste_author)
    response = client.delete(f'/api/v1/comments/{comment.id}')

    assert response.status_code == 204
    assert not Comment.objects.filter(pk=comment.id).exists()
    assert CommentCreationEvent.objects.filter(
        comment_id_snapshot=comment.id).exists()
