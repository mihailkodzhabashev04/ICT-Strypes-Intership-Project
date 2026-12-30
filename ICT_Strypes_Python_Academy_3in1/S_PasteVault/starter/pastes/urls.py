from django.http import JsonResponse
from django.urls import path, re_path
from django.views.decorators.csrf import csrf_exempt
from .views import (
    HealthView,
    RegisterView,
    LoginView,
    PasteListCreateView,
    PasteDetailView,
    PasteCommentsView,
    CommentDetailView,
    DailyReportView,
)


@csrf_exempt
def api_not_found(request):
    return JsonResponse(
        {'code': 'NOT_FOUND', 'detail': 'API endpoint not found.'},
        status=404,
    )


urlpatterns = [
    path('health', HealthView.as_view()),
    path('api/v1/auth/register', RegisterView.as_view()),
    path('api/v1/auth/login', LoginView.as_view()),
    path('api/v1/pastes', PasteListCreateView.as_view()),
    path('api/v1/pastes/<uuid:paste_id>', PasteDetailView.as_view()),
    path(
        'api/v1/pastes/<uuid:paste_id>/comments',
        PasteCommentsView.as_view(),
    ),
    path('api/v1/comments/<int:comment_id>', CommentDetailView.as_view()),
    path('api/v1/analytics/daily', DailyReportView.as_view()),
    re_path(r'^api/v1/.*$', api_not_found),
]
