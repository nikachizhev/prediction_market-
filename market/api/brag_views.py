"""«Карточка-хвастовство» (spec E12.5): share a won prediction with one's referral link. Filled in by T49."""
from __future__ import annotations

from django.http import JsonResponse

from .views import endpoint


@endpoint("POST")
def brag(request, pk: int):
    return JsonResponse({"error": "Скоро."}, status=501)
