from datetime import timedelta, datetime, timezone
from pastes.visibility import may_read, is_paste_expired


def test_unlisted_needs_direct_link_for_non_author():
    assert may_read('UNLISTED', is_author=False,
                    is_expired=False, direct_link=True)
    assert not may_read('UNLISTED', is_author=False,
                        is_expired=False, direct_link=False)


def test_private_is_visible_only_to_author():
    assert may_read('PRIVATE', is_author=True,
                    is_expired=False, direct_link=True)
    assert not may_read('PRIVATE', is_author=False,
                        is_expired=False, direct_link=True)


def test_expired_paste_is_not_readable_even_by_author():
    assert not may_read('PUBLIC', is_author=True,
                        is_expired=True, direct_link=True)


def test_public_is_readable_by_guest():
    assert may_read('PUBLIC', is_author=False,
                    is_expired=False, direct_link=True)
    assert may_read('PUBLIC', is_author=False,
                    is_expired=False, direct_link=False)


def test_expiration_boundary():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    assert not is_paste_expired(None, now=now)
    assert is_paste_expired(now - timedelta(seconds=1), now=now)
    assert is_paste_expired(now, now=now)
    assert not is_paste_expired(now + timedelta(seconds=1), now=now)
