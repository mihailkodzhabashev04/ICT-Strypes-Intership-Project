"""Business operation boundaries: implement atomically, not in the API \
layer."""
from datetime import date, timedelta, timezone
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.db.models.functions import TruncDate
from .models import Paste, AuditEvent, Comment, CommentCreationEvent


@transaction.atomic
def create_paste(*, author, payload: dict) -> Paste:
    paste = Paste.objects.create(author=author, **payload)
    AuditEvent.objects.create(
        actor=author,
        paste_uuid=paste.id,
        action=AuditEvent.Action.CREATED,
    )
    return paste


@transaction.atomic
def create_comment(*, paste: Paste, author, body: str) -> Comment:
    comment = Comment.objects.create(paste=paste, author=author, body=body)
    CommentCreationEvent.objects.create(
        actor=author,
        comment_id_snapshot=comment.id,
        created_at=comment.created_at,
    )
    return comment


@transaction.atomic
def update_paste(*, paste: Paste, actor, changes: dict) -> Paste:
    paste = Paste.objects.select_for_update().get(pk=paste.pk)

    if paste.author_id != actor.pk:
        raise PermissionDenied('Only the author can update this paste.')

    allowed = {'title', 'content', 'visibility', 'expires_at'}
    if set(changes) - allowed:
        raise ValueError('Changes contain unsupported fields.')

    for field, value in changes.items():
        setattr(paste, field, value)

    paste.save()
    AuditEvent.objects.create(
        actor=actor,
        paste_uuid=paste.id,
        action=AuditEvent.Action.UPDATED,
    )
    return paste


@transaction.atomic
def delete_paste(*, paste: Paste, actor) -> None:
    paste = Paste.objects.select_for_update().get(pk=paste.pk)

    if paste.author_id != actor.pk:
        raise PermissionDenied('Only the author can delete this paste.')

    paste_id = paste.id
    paste.delete()
    AuditEvent.objects.create(
        actor=actor,
        paste_uuid=paste_id,
        action=AuditEvent.Action.DELETED,
    )


def daily_activity(*, user, from_date: date, to_date: date) -> list[dict]:
    paste_rows = (
        AuditEvent.objects.filter(actor=user, action=AuditEvent.Action.CREATED)
        .annotate(day=TruncDate('created_at', tzinfo=timezone.utc))
        .filter(day__range=(from_date, to_date))
        .values('day')
        .annotate(count=Count('id'))
    )
    comment_rows = (
        CommentCreationEvent.objects.filter(actor=user)
        .annotate(day=TruncDate('created_at', tzinfo=timezone.utc))
        .filter(day__range=(from_date, to_date))
        .values('day')
        .annotate(count=Count('id'))
    )

    paste_counts = {row['day']: row['count'] for row in paste_rows}
    comment_counts = {row['day']: row['count'] for row in comment_rows}

    days = []
    for offset in range((to_date - from_date).days + 1):
        day = from_date + timedelta(days=offset)
        days.append({
            'date': day.isoformat(),
            'pastes_created': paste_counts.get(day, 0),
            'comments_created': comment_counts.get(day, 0),
        })
    return days
