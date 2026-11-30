from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from django.http import JsonResponse
from django.urls import path, include


def api_root(request):
    return JsonResponse({
        'message': 'StudyFlow API',
        'endpoints': {
            'profile': '/api/users/profiles/me/',
            'notebooks': '/api/notebooks/notebooks/',
            'upload_pdf': '/api/notebooks/notebooks/{id}/upload_pdf/',
            'admin': '/admin/',
        },
    })


urlpatterns = [
    path('', api_root),
    path('api/', api_root),
    path('admin/', admin.site.urls),
    path('api/users/', include('users.urls')),
    path('api/materials/', include('materials.urls')),
    path('api/flashcards/', include('flashcards.urls')),
    path('api/quizzes/', include('quizzes.urls')),
    path('api/analytics/', include('analytics.urls')),
    path('api/notebooks/', include('notebooks.urls')),
    path('api/study/', include('study_sessions.urls')),
    path('api/exercises/', include('exercises.urls')),
    path('api/live/', include('live.urls')),

]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
