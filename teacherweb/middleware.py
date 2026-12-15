"""Vercel har bir deployga alohida manzil beradi va u eski kod hamda eski sozlamalar bilan qotib qoladi."""
from django.conf import settings
from django.http import HttpResponseRedirect


class CanonicalHostMiddleware:
    """Deployning vaqtinchalik manziliga kirganlarni saytning asosiy manziliga yo‘naltiradi."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in ("GET", "HEAD") and request.get_host() in settings.DEPLOYMENT_HOSTS:
            return HttpResponseRedirect(f"https://{settings.CANONICAL_HOST}{request.get_full_path()}")
        return self.get_response(request)
