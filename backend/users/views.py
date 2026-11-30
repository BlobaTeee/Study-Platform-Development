import logging

from django.utils.translation import gettext as _
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import UserProfile
from .serializers import UserProfileSerializer

logger = logging.getLogger(__name__)


class UserProfileViewSet(viewsets.ModelViewSet):
    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return UserProfile.objects.filter(user=self.request.user)

    @action(detail=False, methods=['get', 'delete'])
    def me(self, request):
        if request.method == 'DELETE':
            return self._delete_account(request)
        profile = UserProfile.objects.get(user=request.user)
        serializer = self.get_serializer(profile)
        return Response(serializer.data)

    def _delete_account(self, request):
        from .services import supabase_admin

        user = request.user
        uid = user.profile.supabase_uid
        if supabase_admin.is_configured():
            if not supabase_admin.delete_auth_user(uid):
                return Response(
                    {'detail': _('Could not delete the account right now. Try again in a minute.')},
                    status=503)
        else:
            logger.warning('SUPABASE_SERVICE_ROLE_KEY not set: auth user %s left at Supabase '
                           'after local deletion', uid)
        user.delete()
        return Response(status=204)

    @action(detail=False, methods=['put'])
    def update_profile(self, request):
        profile = UserProfile.objects.get(user=request.user)
        serializer = self.get_serializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)
