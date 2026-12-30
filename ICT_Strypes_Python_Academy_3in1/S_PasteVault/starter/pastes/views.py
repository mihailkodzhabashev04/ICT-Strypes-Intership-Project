"""Authentication is a completed example. Core exam endpoints remain \
candidate work."""
import re
from django.contrib.auth import authenticate
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
from datetime import date
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from .serializers import (
    RegistrationSerializer,
    LoginSerializer,
    PasteResponseSerializer,
    PasteListSerializer,
    PasteWriteSerializer,
    CommentWriteSerializer,
    CommentResponseSerializer,
)
from .services import (
    create_paste,
    create_comment,
    update_paste,
    delete_paste,
    daily_activity,
)
from .models import Paste, Comment
from .visibility import is_paste_expired, may_read
from .exceptions import describe_errors


class HealthView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({'status': 'ok', 'service': 'pastevault'})


class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            {'id': user.id, 'username': user.username},
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(request, **serializer.validated_data)
        if user is None or not user.is_active:
            return Response(
                {
                    'code': 'INVALID_CREDENTIALS',
                    'detail': 'Invalid username or password.',
                },
                status=401,
            )
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'token_type': 'Token'})


class ExamEndpoint(APIView):
    # Candidates replace this handler with a full endpoint with permissions.
    def get(self, request, *args, **kwargs): return Response(
        {'code': 'NOT_IMPLEMENTED', 'detail': 'Implement GET.'}, status=501)

    def post(self, request, *args, **kwargs): return Response(
        {'code': 'NOT_IMPLEMENTED', 'detail': 'Implement POST.'}, status=501)

    def patch(self, request, *args, **kwargs): return Response(
        {'code': 'NOT_IMPLEMENTED', 'detail': 'Implement PATCH.'}, status=501)
    def delete(self, request, *args, **kwargs): return Response(
        {'code': 'NOT_IMPLEMENTED', 'detail': 'Implement DELETE.'}, status=501)


class PasteListCreateView(ExamEndpoint):
    def get(self, request):
        mine = request.query_params.get('mine', '').lower() == 'true'
        if mine and not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            page = int(request.query_params.get('page', '1'))
            page_size = int(request.query_params.get('page_size', '20'))
        except ValueError:
            return Response(
                {'code': 'INVALID_PAGINATION',
                    'detail': 'Invalid page or page_size.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if page < 1 or not 1 <= page_size <= 50:
            return Response(
                {'code': 'INVALID_PAGINATION',
                    'detail': 'Invalid page or page_size.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pastes = Paste.objects.filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
        )
        if mine:
            pastes = pastes.filter(author=request.user)
        else:
            pastes = pastes.filter(visibility=Paste.Visibility.PUBLIC)

        query = request.query_params.get('q')
        if query:
            pastes = pastes.filter(title__icontains=query)

        pastes = pastes.order_by('-created_at', 'id')
        count = pastes.count()
        start = (page - 1) * page_size
        results = pastes[start:start + page_size] if start < count else []

        return Response({
            'count': count,
            'page': page,
            'results': PasteListSerializer(results, many=True).data,
        })

    def post(self, request):
        if not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = PasteWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {'code': 'INVALID_INPUT',
                    'detail': describe_errors(serializer.errors)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        paste = create_paste(author=request.user,
                             payload=serializer.validated_data)
        return Response(
            PasteResponseSerializer(paste).data,
            status=status.HTTP_201_CREATED,
        )


class PasteDetailView(ExamEndpoint):
    def get(self, request, paste_id):
        paste = Paste.objects.filter(pk=paste_id).first()

        if paste is None or not may_read(
            paste.visibility,
            is_author=(
                request.user.is_authenticated
                and request.user.pk == paste.author_id
            ),
            is_expired=is_paste_expired(paste.expires_at, now=timezone.now()),
            direct_link=True,
        ):
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Paste not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(PasteResponseSerializer(paste).data)

    @transaction.atomic
    def patch(self, request, paste_id):
        paste = Paste.objects.select_for_update().filter(pk=paste_id).first()

        if paste is None or not may_read(
            paste.visibility,
            is_author=(
                request.user.is_authenticated
                and request.user.pk == paste.author_id
            ),
            is_expired=is_paste_expired(paste.expires_at, now=timezone.now()),
            direct_link=True,
        ):
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Paste not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if paste.author_id != request.user.pk:
            return Response(
                {
                    'code': 'FORBIDDEN',
                    'detail': 'Only the author can update this paste.',
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PasteWriteSerializer(
            paste, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(
                {'code': 'INVALID_INPUT',
                    'detail': describe_errors(serializer.errors)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        paste = update_paste(paste=paste, actor=request.user,
                             changes=serializer.validated_data)
        return Response(PasteResponseSerializer(paste).data)

    @transaction.atomic
    def delete(self, request, paste_id):
        paste = Paste.objects.select_for_update().filter(pk=paste_id).first()

        if paste is None:
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Paste not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        is_author = (
            request.user.is_authenticated
            and request.user.pk == paste.author_id
        )
        if not is_author and not may_read(
            paste.visibility,
            is_author=False,
            is_expired=is_paste_expired(
                paste.expires_at, now=timezone.now()
            ),
            direct_link=True,
        ):
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Paste not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not is_author:
            return Response(
                {
                    'code': 'FORBIDDEN',
                    'detail': 'Only the author can delete this paste.',
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        delete_paste(paste=paste, actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasteCommentsView(ExamEndpoint):
    def get(self, request, paste_id):
        paste = Paste.objects.filter(pk=paste_id).first()

        if paste is None or not may_read(
            paste.visibility,
            is_author=(
                request.user.is_authenticated
                and request.user.pk == paste.author_id
            ),
            is_expired=is_paste_expired(paste.expires_at, now=timezone.now()),
            direct_link=True,
        ):
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Paste not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        comments = paste.comments.order_by('created_at', 'id')
        return Response(CommentResponseSerializer(comments, many=True).data)

    @transaction.atomic
    def post(self, request, paste_id):
        paste = Paste.objects.select_for_update().filter(pk=paste_id).first()

        if paste is None or not may_read(
            paste.visibility,
            is_author=(
                request.user.is_authenticated
                and request.user.pk == paste.author_id
            ),
            is_expired=is_paste_expired(paste.expires_at, now=timezone.now()),
            direct_link=True,
        ):
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Paste not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = CommentWriteSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {'code': 'INVALID_INPUT',
                    'detail': describe_errors(serializer.errors)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        comment = create_comment(
            paste=paste,
            author=request.user,
            body=serializer.validated_data['body'],
        )
        return Response(
            CommentResponseSerializer(comment).data,
            status=status.HTTP_201_CREATED,
        )


class CommentDetailView(ExamEndpoint):
    @transaction.atomic
    def delete(self, request, comment_id):
        paste_id = Comment.objects.filter(pk=comment_id).values_list(
            'paste_id', flat=True
        ).first()
        paste = Paste.objects.select_for_update().filter(pk=paste_id).first()
        comment = (
            Comment.objects.select_for_update().filter(
                pk=comment_id, paste_id=paste_id
            ).first()
            if paste else None
        )

        if comment is None:
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Comment not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        is_allowed = request.user.is_authenticated and (
            request.user.pk == comment.author_id
            or request.user.pk == paste.author_id
        )
        if not is_allowed and not may_read(
            paste.visibility,
            is_author=False,
            is_expired=is_paste_expired(paste.expires_at, now=timezone.now()),
            direct_link=True,
        ):
            return Response(
                {'code': 'NOT_FOUND', 'detail': 'Comment not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not is_allowed:
            return Response(
                {
                    'code': 'FORBIDDEN',
                    'detail': 'Cannot delete this comment.',
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        comment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DailyReportView(ExamEndpoint):
    def get(self, request):
        if not request.user.is_authenticated:
            return Response(
                {'code': 'AUTHENTICATION_REQUIRED',
                    'detail': 'Authentication required.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        from_text = request.query_params.get('from', '')
        to_text = request.query_params.get('to', '')

        try:
            if not all(
                re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value)
                for value in (from_text, to_text)
            ):
                raise ValueError('Invalid date format')

            from_date = date.fromisoformat(from_text)
            to_date = date.fromisoformat(to_text)
            if from_date > to_date or (to_date - from_date).days > 30:
                raise ValueError('Invalid date range')
        except ValueError:
            return Response(
                {
                    'code': 'INVALID_DATE_RANGE',
                    'detail': 'Provide a valid range of at most 31 days.',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({
            'from': from_text,
            'to': to_text,
            'timezone': 'UTC',
            'days': daily_activity(
                user=request.user,
                from_date=from_date,
                to_date=to_date,
            ),
        })
