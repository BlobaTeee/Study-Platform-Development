from math import ceil

from asgiref.sync import iscoroutinefunction

from django.core.cache import cache
from django.utils.decorators import sync_and_async_middleware
from django.utils.translation import gettext as _
from rest_framework.exceptions import Throttled
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import exception_handler as drf_exception_handler


class GenerationRateThrottle(UserRateThrottle):
    scope = 'generate'

    def allow_request(self, request, view):
        allowed = super().allow_request(request, view)
        if not allowed:
            getattr(request, '_request', request)._generation_throttled = True
        if allowed and getattr(self, "key", None):
            django_request = getattr(request, '_request', request)
            django_request._generation_charge = (self.key, self.now, self.duration)
        return allowed


def refund(key: str, stamp: float, duration: int) -> None:
    history = cache.get(key, [])
    if stamp in history:
        history.remove(stamp)
        cache.set(key, history, duration)


@sync_and_async_middleware
def RefundFailedGeneration(get_response):
    def settle(request, response):
        charge = getattr(request, '_generation_charge', None)
        if charge and response.status_code >= 500:
            refund(*charge)
        return response

    if iscoroutinefunction(get_response):
        async def middleware(request):
            return settle(request, await get_response(request))
    else:
        def middleware(request):
            return settle(request, get_response(request))
    return middleware


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if isinstance(exc, Throttled) and response is not None:
        request = context.get('request')
        if getattr(getattr(request, '_request', request), '_generation_throttled', False):
            minutes = max(1, ceil((exc.wait or 60) / 60))
            response.data = {'detail': _("You've used this hour's AI requests. Try again in %(minutes)s min.")
                             % {'minutes': minutes}}
        else:
            response.data = {'detail': _('That was a lot at once. Wait a few seconds and try again.')}
    return response
