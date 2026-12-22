"""Mutual friendships and personal invitations to existing questions."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .identity import get_trader
from .models import ContactRestriction, Friendship, MarketInvitation, Notification, Question, Trader
from .notifications import notify
from .access import visible_questions


def lock_contacts(first, second):
    # Serialize changes even when no friendship exists yet.
    list(Trader.objects.select_for_update().filter(pk__in=[first, second]).order_by("pk").values_list("pk", flat=True))


def blocked_between(a, b):
    return ContactRestriction.objects.filter(
        Q(owner=a, target=b) | Q(owner=b, target=a), blocked=True,
    ).exists()


def request_paused(sender, recipient):
    return ContactRestriction.objects.filter(
        owner=recipient, target=sender, requests_after__gt=timezone.now(),
    ).exists()


def pause_requests(recipient, sender):
    ContactRestriction.objects.update_or_create(owner=recipient, target=sender, defaults={
        "requests_after": timezone.now() + timedelta(hours=24),
    })


def hidden_avatars(viewer):
    if viewer is None:
        return set()
    return set(ContactRestriction.objects.filter(
        Q(blocked=True) | Q(allow_avatar=False), target=viewer,
    ).values_list("owner_id", flat=True))


def visible_bettors(viewer):
    hidden = ContactRestriction.objects.filter(target=viewer, allow_bets=False).values_list("owner_id", flat=True)
    return accepted_ids(viewer).difference(hidden)


def friends_of(trader):
    pairs = Friendship.objects.filter(Q(first=trader) | Q(second=trader), accepted=True)
    ids = [p.second_id if p.first_id == trader.pk else p.first_id for p in pairs]
    return Trader.objects.filter(pk__in=ids, user__is_active=True).select_related("user")


@login_required
def index(request):
    trader = get_trader(request)
    if request.method == "POST":
        action = request.POST.get("action")
        with transaction.atomic():
            if action == "request":
                target = Trader.objects.filter(user__username__iexact=request.POST.get("username", "").strip(), user__is_active=True).first()
                if not target or target.pk == trader.pk:
                    messages.error(request, "Участник не найден или вы указали себя.")
                else:
                    first, second = sorted([trader.pk, target.pk])
                    lock_contacts(first, second)
                    if blocked_between(trader, target) or request_paused(trader, target):
                        messages.error(request, "Сейчас нельзя отправить заявку.")
                        return redirect("market:friends")
                    pair, created = Friendship.objects.get_or_create(first_id=first, second_id=second, defaults={"requested_by": trader})
                    if created:
                        notify(target, f"{trader.display_name} хочет добавить вас в друзья.", kind="friend_request")
                    messages.info(request, "Заявка отправлена." if created else "Заявка уже существует или вы уже друзья.")
            elif action in ("accept", "remove"):
                pair = get_object_or_404(Friendship.objects.select_for_update().filter(Q(first=trader) | Q(second=trader)), pk=request.POST.get("pair_id"))
                if action == "accept":
                    if pair.requested_by_id == trader.pk or pair.accepted:
                        messages.error(request, "Эту заявку нельзя принять.")
                    else:
                        pair.accepted = True
                        pair.save(update_fields=["accepted"])
                        notify(pair.requested_by, f"{trader.display_name} принял вашу заявку в друзья.", kind="friend_accepted")
                        messages.success(request, "Друг добавлен.")
                else:
                    if not pair.accepted and pair.requested_by_id != trader.pk:
                        pause_requests(trader, pair.requested_by)
                    pair.delete()
                    messages.success(request, "Заявка или дружба удалена.")
        return redirect("market:friends")
    pairs = Friendship.objects.filter(Q(first=trader) | Q(second=trader)).select_related("first__user", "second__user")
    rows = [{"pair": p, "person": p.second if p.first_id == trader.pk else p.first,
             "incoming": p.requested_by_id != trader.pk} for p in pairs]
    query = request.GET.get("q", "").strip()[:100]
    results = Trader.objects.none()
    if len(query) >= 2:
        results = Trader.objects.filter(user__is_active=True, user__username__icontains=query).exclude(pk=trader.pk).select_related("user")[:20]
    return render(request, "market/friends.html", {
        "rows": rows, "results": results, "query": query,
        "invitations": MarketInvitation.objects.filter(recipient=trader, question__in=visible_questions(trader)).select_related("sender", "question")[:30],
    })


def manual_notices(sender):
    return Notification.objects.filter(key__startswith=f"friends:{sender.pk}:")


def capped_recipients(sender):
    return manual_notices(sender).filter(created_at__gte=timezone.now() - timedelta(hours=24)).order_by().values(
        "recipient_id").annotate(total=Count("pk")).filter(total__gte=3).values("recipient_id")


@login_required
@transaction.atomic
def invite(request, pk):
    trader = get_trader(request)
    question = get_object_or_404(visible_questions(trader), pk=pk)
    available = question.status == Question.Status.OPEN and (not question.deadline or question.deadline > timezone.now())
    if request.method == "POST":
        Trader.objects.select_for_update().get(pk=trader.pk)
    refused = ContactRestriction.objects.filter(target=trader, allow_invites=False).values("owner_id")
    friends = friends_of(trader).exclude(pk__in=refused)
    if question.creator_id == trader.pk:
        friends = friends.exclude(pk__in=ContactRestriction.objects.filter(owner=trader, allow_markets=False).values("target_id"))
    if question.group_id:
        friends = friends.filter(memberships__group_id=question.group_id, memberships__status="active")
    if request.method == "POST":
        if not available:
            messages.error(request, "Этот вопрос больше не принимает ответы.")
        else:
            recipient = get_object_or_404(friends, pk=request.POST.get("friend_id"))
            if manual_notices(trader).filter(recipient=recipient, question=question).exists() or (
                    question.creator_id == trader.pk and Notification.objects.filter(
                        recipient=recipient, question=question, kind="author_market").exists()):
                messages.info(request, "Друг уже получил этот рынок.")
                return redirect("market:invite_friend", pk=pk)
            if capped_recipients(trader).filter(recipient=recipient).exists():
                messages.error(request, "Уже отправлено три рынка за последние 24 часа.")
                return redirect("market:invite_friend", pk=pk)
            _, created = MarketInvitation.objects.get_or_create(sender=trader, recipient=recipient, question=question)
            if created:
                notify(recipient, f"{trader.display_name} приглашает вас: {question.title}", kind="market_invite",
                       question=question, key=f"friends:{trader.pk}:{question.pk}:{recipient.pk}")
            messages.success(request, "Приглашение появится у друга в разделе «Друзья»." if created else "Вы уже пригласили этого друга.")
        return redirect("market:invite_friend", pk=pk)
    return render(request, "market/invite_friend.html", {"question": question, "friends": friends, "available": available})


def accepted_ids(trader):
    """Mini App accounts can exist without a Django User."""
    pairs = Friendship.objects.filter(Q(first=trader) | Q(second=trader), accepted=True)
    return {b if a == trader.pk else a for a, b in pairs.values_list("first_id", "second_id")}
