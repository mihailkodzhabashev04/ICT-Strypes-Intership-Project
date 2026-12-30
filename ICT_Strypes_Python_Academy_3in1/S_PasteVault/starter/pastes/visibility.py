from typing import Literal

Visibility = Literal['PUBLIC', 'UNLISTED', 'PRIVATE']


def may_read(
    visibility: Visibility,
    *,
    is_author: bool,
    is_expired: bool,
    direct_link: bool,
) -> bool:
    if is_expired:
        return False
    """Implement paste visibility independent of database and HTTP code."""
    if is_author:
        return True
    if visibility == 'PUBLIC':
        return True
    if visibility == 'UNLISTED' and direct_link:
        return True
    return False


def is_paste_expired(expires_at, *, now):
    return expires_at is not None and expires_at <= now
