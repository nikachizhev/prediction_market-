"""«Карточка-хвастовство» (spec E12.5): share a won prediction with one's referral link.

The only place where a participant's side becomes visible to others, and only by their own tap.
"""
from __future__ import annotations

from django.http import JsonResponse

from .. import share as sharing
from ..events import BRAG_SHARE, log_event
from ..telegram import TelegramError
from .views import BadRequest, endpoint, get_market


@endpoint("POST")
def brag(request, pk: int):
    trader = request.trader
    question = get_market(trader, pk)
    root = question.parent or question
    if not sharing.can_brag(trader, root):
        raise BadRequest("Поделиться можно только выигрышем в завершённом рынке.")
    text = sharing.brag_text(trader, root)
    try:
        prepared_id = sharing.prepare_brag(trader, root, text)
    except TelegramError:
        log_event(trader, BRAG_SHARE, {"market": root.pk, "via": "link"})
        # The client falls back to t.me/share with the same text and link.
        return JsonResponse({"error": "Telegram сейчас недоступен. Поделитесь ссылкой.", "text": text}, status=503)
    log_event(trader, BRAG_SHARE, {"market": root.pk, "via": "prepared_message"})
    return {"prepared_message_id": prepared_id, "text": text}
