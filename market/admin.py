from django.contrib import admin, messages
from django.urls import path, reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils.html import format_html

from .evidence import evidence_response

from . import services
from .models import Payout, Position, Question, Trade, Trader, EmailVerification, PublicationDecision
from .models import BotMessage, Dispute, Event, LedgerEntry, MarketComplaint, ReferralReward
from .question_forms import ResultForm
from .participation import finish
from .models import Group, GroupMembership, Notification
from .models import ChatPost
from .models import ModerationAction, ModerationDelivery, DisputeDecision, DisputeDelivery, ModerationContact
from . import chat_disputes, moderation


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "owner")
    search_fields = ("name",)
    readonly_fields = ("owner",)


@admin.register(GroupMembership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("group", "trader", "status")


@admin.register(ChatPost)
class ChatPostAdmin(admin.ModelAdmin):
    """The bot's outbox to closed chats (spec E8.4): read only, the worker owns the rows."""
    list_display = ("group", "kind", "status", "send_after", "sent_at")
    list_filter = ("status", "kind")
    search_fields = ("group__name", "key")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("recipient", "kind", "created_at", "read_at")
    readonly_fields = ("recipient", "text", "kind", "question", "group", "key", "created_at")

admin.site.site_header = "Рынок прогнозов · Управление"
admin.site.site_title = "Админка рынка"
admin.site.index_title = "Пользователи, рынки и операции"


@admin.register(Trader)
class TraderAdmin(admin.ModelAdmin):
    list_display = ("name", "pseudonym", "user", "balance", "mascot")
    search_fields = ("name", "pseudonym", "user__username", "user__email")
    list_filter = ("mascot", "show_real_name")
    readonly_fields = ("balance", "telegram_chat_id", "user")
    list_select_related = ("user",)


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("title", "publication_state", "background_check", "kind", "source_type", "status", "outcome", "deadline", "result_link")
    list_filter = ("publication_state", "background_check", "resolution_state", "kind", "status", "category", "source_type")
    search_fields = ("title", "resolution_criteria")
    readonly_fields = ("status", "outcome", "answer", "q_yes", "q_no", "pool_yes", "pool_no", "created_at", "resolved_at", "hidden_at", "moderation_hidden", "refund_compensation",
                       # Phase 3d: who stated the outcome and the bond are money state — only services change them.
                       "proposed_by", "proposal_bond", "evidence_requested_at", "evidence_reminded_at",
                       "participants_asked_at", "evidence_link")
    actions = ["decide_yes", "decide_no", "decide_cancel", "unhide", "resolve_yes", "resolve_no", "close_selected", "annul_selected"]

    def get_readonly_fields(self, request, obj=None):
        fields = self.readonly_fields + ("publication_state", "publication_reason", "publication_hash", "publication_job", "publication_attempts", "publication_retry_at")
        if obj:
            fields += ("group", "kind", "creator", "b", "alpha", "initial_prob", "options", "number_min", "number_max", "tolerance", "resolution_criteria", "source_ref", "source_type")
        return fields

    def get_exclude(self, request, obj=None):
        # The default file widget links straight to storage. Use the permission-checked link instead.
        return (*(super().get_exclude(request, obj) or ()), "evidence")

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        if self.has_change_permission(request):
            for name in ('publish_checked', 'reject_publication'):
                action = getattr(type(self), name)
                actions[name] = (action, name, action.short_description)
        return actions

    @admin.action(description='Одобрить публикацию после ручной проверки')
    def publish_checked(self, request, queryset):
        return self._publication_action(request, queryset, 'approved', 'publish_checked')

    @admin.action(description='Отклонить публикацию и вернуть резерв создания')
    def reject_publication(self, request, queryset):
        return self._publication_action(request, queryset, 'rejected', 'reject_publication')

    def _publication_action(self, request, queryset, decision, action):
        import json
        from django.core import signing
        from django.template.response import TemplateResponse
        from .premoderation import digest, snapshot, review_manually
        if not self.has_change_permission(request):
            raise PermissionDenied()
        questions = list(queryset.filter(parent__isnull=True))
        selected = {q.pk for q in questions}
        if request.POST.get('confirm_publication') == 'yes':
            changed = 0
            for token in request.POST.getlist('publication_token'):
                try:
                    data = signing.loads(token, salt='publication-review', max_age=3600)
                    if data['id'] not in selected or data['decision'] != decision or data['user'] != request.user.pk:
                        raise signing.BadSignature()
                    changed += bool(review_manually(data['id'], decision, request.user, expected_hash=data['hash']))
                except (signing.BadSignature, KeyError, TypeError):
                    self.message_user(request, 'Подтверждение устарело или повреждено. Проверьте текст заново.', messages.ERROR)
            self.message_user(request, f'Сохранено решений: {changed}. Изменённые тексты не одобрены; просроченные остаются на проверке.')
            return None
        rows = []
        for q in questions:
            payload = snapshot(q)
            token = signing.dumps({'id': q.pk, 'hash': digest(payload), 'decision': decision, 'user': request.user.pk}, salt='publication-review')
            rows.append({'question': q, 'content': json.dumps(payload, ensure_ascii=False, indent=2, default=str), 'token': token})
        return TemplateResponse(request, 'admin/premoderation_confirm.html', {
            **self.admin_site.each_context(request), 'title': 'Проверка публикации', 'rows': rows,
            'action': action, 'decision': decision, 'opts': self.model._meta,
        })

    def get_urls(self):
        return [
            path("<int:pk>/result/", self.admin_site.admin_view(self.result_view), name="market_question_result"),
            path("<int:pk>/evidence/", self.admin_site.admin_view(self.evidence_view), name="market_question_evidence"),
        ] + super().get_urls()

    @admin.display(description="Сохранённое доказательство")
    def evidence_link(self, obj):
        root = (obj.parent or obj) if obj else None
        if not root or not root.evidence:
            return "—"
        return format_html('<a href="{}">Открыть файл</a>', reverse("admin:market_question_evidence", args=[obj.pk]))

    def evidence_view(self, request, pk):
        question = get_object_or_404(self.get_queryset(request), pk=pk)
        root = question.parent or question
        if not all(self.has_view_or_change_permission(request, item) for item in (question, root)):
            raise PermissionDenied
        return evidence_response(root.evidence)

    @admin.display(description="Результат")
    def result_link(self, obj):
        from django.utils.html import format_html
        if obj.status in ("resolved", "annulled"):
            return "Завершён"
        return format_html('<a href="{}">Указать результат</a>', reverse("admin:market_question_result", args=[obj.pk]))

    def result_view(self, request, pk):
        question = get_object_or_404(Question, pk=pk)
        if not self.has_change_permission(request, question):
            raise PermissionDenied
        form = ResultForm(request.POST if request.method == "POST" else None, question=question)
        if request.method == "POST" and (question.kind == "poll" or form.is_valid()):
            try:
                finish(question, None, form.cleaned_data.get("value") if question.kind != "poll" else None, administrator=True)
            except services.MarketError as exc:
                self.message_user(request, str(exc), messages.ERROR)
            else:
                self.log_change(request, question, "Результат опубликован через форму администратора")
                self.message_user(request, "Результат сохранён, выплаты выполнены.")
                return redirect("admin:market_question_changelist")
        return render(request, "admin/market_result.html", {**self.admin_site.each_context(request), "title": "Завершить вопрос", "question": question, "form": form})
    filter_horizontal = ("conflicted_traders",)
    def save_model(self, request, obj, form, change):
        if not change:
            from . import lmsr

            if obj.kind == "lmsr":
                obj.q_yes, obj.q_no = lmsr.initial_q(obj.initial_prob, obj.b)
            if obj.kind == "cpmm":
                obj.pool_yes = obj.pool_no = obj.b
        super().save_model(request, obj, form, change)

    def _apply(self, request, queryset, fn, label):
        for q in queryset:
            try:
                fn(q)
            except services.MarketError as e:
                self.message_user(request, f"{q.title}: {e}", messages.ERROR)
            else:
                self.log_change(request, q, label)
                self.message_user(request, f"{q.title}: {label}")

    @admin.action(description="Закрыть участие без определения результата")
    def close_selected(self, request, queryset):
        self._apply(request, queryset, services.close_betting, "участие закрыто")

    @staticmethod
    def _direct(fn):
        """Manual resolution must not bypass a creator's outcome that is in the dispute flow."""
        def run(q):
            if q.resolution_state in (Question.Resolution.PENDING, Question.Resolution.DISPUTED):
                raise services.MarketError("Итог уже указан — используйте «Решение по спору».")
            return fn(q)
        return run

    @admin.action(description="Разрешить ДА")
    def resolve_yes(self, request, queryset):
        self._apply(request, queryset, self._direct(lambda q: services.resolve(q, "yes")), "разрешён ДА")

    @admin.action(description="Разрешить НЕТ")
    def resolve_no(self, request, queryset):
        self._apply(request, queryset, self._direct(lambda q: services.resolve(q, "no")), "разрешён НЕТ")

    @admin.action(description="Аннулировать")
    def annul_selected(self, request, queryset):
        self._apply(request, queryset, self._direct(services.annul), "аннулирован")

    @admin.action(description="Решение по спору: ДА")
    def decide_yes(self, request, queryset):
        self._apply(request, queryset, lambda q: chat_disputes.team_decide(q, "yes"), "спор решён: ДА")

    @admin.action(description="Решение по спору: НЕТ")
    def decide_no(self, request, queryset):
        self._apply(request, queryset, lambda q: chat_disputes.team_decide(q, "no"), "спор решён: НЕТ")

    @admin.action(description="Решение по спору: отменить рынок")
    def decide_cancel(self, request, queryset):
        self._apply(request, queryset, lambda q: chat_disputes.team_decide(q, "cancel"), "спор решён: отмена")

    @admin.action(description="Вернуть скрытый жалобами рынок в ленту")
    def unhide(self, request, queryset):
        def run(q):
            from django.db import transaction
            with transaction.atomic():
                report = q.complaints.filter(status=MarketComplaint.Status.PENDING).first()
                if report:
                    moderation.review(report.pk, 'dismiss', user=request.user)
                q.refresh_from_db()
                if q.hidden_at:
                    moderation.restore(q.pk, user=request.user)
        self._apply(request, queryset, run, "возвращён в ленту")


class ReadOnlyLedgerAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]


@admin.register(Trade)
class TradeAdmin(ReadOnlyLedgerAdmin):
    list_display = ("trader", "question", "side", "shares", "cost", "created_at")
    list_filter = ("side", "question__kind")
    search_fields = ("trader__name", "question__title", "trader__user__email")
    list_select_related = ("trader", "question")


@admin.register(EmailVerification)
class VerificationAdmin(ReadOnlyLedgerAdmin):
    list_display = ("user", "email", "sent_at", "verified_at", "expires_at")
    search_fields = ("email", "user__username")
    list_filter = ("verified_at",)
    exclude = ("token_hash",)

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields if f.name != "token_hash"]


for m in (Position, Payout):
    admin.site.register(m, ReadOnlyLedgerAdmin)


@admin.register(PublicationDecision)
class PublicationDecisionAdmin(ReadOnlyLedgerAdmin):
    list_display = ('question', 'decision', 'reason', 'actor', 'model', 'created_at')
    list_filter = ('decision', 'reason')
    readonly_fields = ('question', 'content_hash', 'decision', 'reason', 'actor', 'model', 'created_at')


@admin.register(Dispute)
class DisputeAdmin(ReadOnlyLedgerAdmin):
    list_display = ("question", "trader", "stake", "upheld", "created_at")
    list_filter = ("upheld",)
    list_select_related = ("question", "trader")


@admin.register(MarketComplaint)
class ComplaintAdmin(ReadOnlyLedgerAdmin):
    list_display = ("question", "trader", "reason", "status", "reviewed_by", "created_at")
    list_filter = ("status",)
    list_select_related = ("question", "trader")
    actions = ['uphold', 'dismiss']

    def _review(self, request, queryset, decision):
        for report in queryset.order_by('id'):
            if not MarketComplaint.objects.filter(pk=report.pk, status=MarketComplaint.Status.PENDING).exists():
                continue
            try:
                moderation.review(report.pk, decision, user=request.user)
            except services.MarketError as exc:
                self.message_user(request, str(exc), messages.ERROR)

    @admin.action(description='Подтвердить жалобы и скрыть рынок')
    def uphold(self, request, queryset):
        self._review(request, queryset, 'hide')

    @admin.action(description='Отклонить новые жалобы рынка')
    def dismiss(self, request, queryset):
        self._review(request, queryset, 'dismiss')


@admin.register(ModerationAction)
class ModerationActionAdmin(ReadOnlyLedgerAdmin):
    list_display = ('question', 'action', 'actor', 'complaint_count', 'created_at')
    list_filter = ('action',)
    list_select_related = ('question',)


@admin.register(ModerationDelivery)
class ModerationDeliveryAdmin(ReadOnlyLedgerAdmin):
    list_display = ('complaint', 'admin_id', 'sent_at', 'attempts', 'next_attempt')
    list_select_related = ('complaint',)


@admin.register(DisputeDecision)
class DisputeDecisionAdmin(ReadOnlyLedgerAdmin):
    list_display = ('question', 'decision', 'actor', 'created_at')
    list_select_related = ('question',)


@admin.register(ModerationContact)
class ModerationContactAdmin(ReadOnlyLedgerAdmin):
    list_display = ('telegram_id', 'name', 'username', 'first_seen', 'last_seen')
    search_fields = ('=telegram_id', 'name', 'username')


@admin.register(DisputeDelivery)
class DisputeDeliveryAdmin(ReadOnlyLedgerAdmin):
    list_display = ('dispute', 'admin_id', 'sent_at', 'attempts', 'next_attempt')


@admin.register(LedgerEntry)
class LedgerAdmin(ReadOnlyLedgerAdmin):
    list_display = ("trader", "kind", "amount", "balance_after", "question", "created_at")
    list_filter = ("kind",)
    list_select_related = ("trader", "question")


@admin.register(Event)
class EventAdmin(ReadOnlyLedgerAdmin):
    list_display = ("name", "trader", "created_at")
    list_filter = ("name",)


@admin.register(BotMessage)
class BotMessageAdmin(ReadOnlyLedgerAdmin):
    list_display = ("trader", "kind", "status", "send_after", "sent_at", "attempts", "question")
    list_filter = ("status", "kind")
    search_fields = ("trader__name", "key", "text")
    list_select_related = ("trader", "question")


@admin.register(ReferralReward)
class ReferralRewardAdmin(ReadOnlyLedgerAdmin):
    list_display = ("friend", "referrer", "granted", "created_at")
    list_filter = ("granted",)
    search_fields = ("friend__name", "referrer__name")
    list_select_related = ("friend", "referrer")


from .models import ChatDisputeReview  # noqa: E402 - kept with its block


@admin.register(ChatDisputeReview)
class ChatDisputeReviewAdmin(ReadOnlyLedgerAdmin):
    """Chat disputes (spec E8.6). The team decides escalated ones via «Решение по спору» in the markets list."""
    list_display = ("question", "group", "created_at", "deadline", "decided_by", "decision", "escalated_at")
    list_filter = ("decision", ("escalated_at", admin.EmptyFieldListFilter))
    list_select_related = ("question", "group", "decided_by")
    exclude = ("messages",)

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields if f.name != "messages"]


from .models import Challenge  # noqa: E402 - kept with its block


@admin.register(Challenge)
class ChallengeAdmin(admin.ModelAdmin):
    """Disputes and doubtful topics of 1-on-1 challenges (spec E11). Money moves only through the service."""
    list_display = ("title", "status", "check_state", "stake", "author", "opponent", "resolves_at", "closed_reason")
    list_filter = ("status", "check_state", "closed_reason")
    search_fields = ("title", "code")
    actions = ("decide_yes", "decide_no", "decide_cancel", "mark_clear", "reject")
    fields = ("title", "criteria", "side", "stake", "status", "check_state", "check_reason", "complaint",
              "author", "author_answer", "author_proof_link", "author_proof_note",
              "opponent", "opponent_answer", "opponent_proof_link", "opponent_proof_note",
              "disputed_by", "dispute_stake", "proof_until", "resolves_at", "expires_at",
              "outcome", "winner", "payout", "burned", "closed_reason", "decided_by", "finished_at")
    readonly_fields = fields

    def get_urls(self):
        return [
            path("<int:pk>/proof/<str:side>/", self.admin_site.admin_view(self.proof_view),
                 name="market_challenge_proof"),
        ] + super().get_urls()

    def proof_view(self, request, pk, side):
        challenge = get_object_or_404(self.get_queryset(request), pk=pk)
        if not self.has_view_or_change_permission(request, challenge):
            raise PermissionDenied
        if side not in ("author", "opponent"):
            raise Http404
        return evidence_response(getattr(challenge, f"{side}_proof"))

    def _proof_link(self, obj, side):
        if not obj or not getattr(obj, f"{side}_proof"):
            return "—"
        return format_html('<a href="{}">Открыть файл</a>',
                           reverse("admin:market_challenge_proof", args=[obj.pk, side]))

    @admin.display(description="Доказательство автора")
    def author_proof_link(self, obj):
        return self._proof_link(obj, "author")

    @admin.display(description="Доказательство соперника")
    def opponent_proof_link(self, obj):
        return self._proof_link(obj, "opponent")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def _decide(self, request, queryset, outcome):
        done = 0
        for challenge in queryset:
            try:
                services.decide_challenge(challenge, outcome, actor=f"django:{request.user.pk}")
                done += 1
            except services.MarketError as exc:
                self.message_user(request, f"«{challenge.title}»: {exc}", messages.ERROR)
        if done:
            self.message_user(request, f"Споров решено: {done}.")

    @admin.action(description="Спор: итог ДА", permissions=["change"])
    def decide_yes(self, request, queryset):
        self._decide(request, queryset, "yes")

    @admin.action(description="Спор: итог НЕТ", permissions=["change"])
    def decide_no(self, request, queryset):
        self._decide(request, queryset, "no")

    @admin.action(description="Спор: отменить с возвратом ставок", permissions=["change"])
    def decide_cancel(self, request, queryset):
        self._decide(request, queryset, "cancel")

    @admin.action(description="Проверка: нарушений нет", permissions=["change"])
    def mark_clear(self, request, queryset):
        count = queryset.exclude(check_state="rejected").update(check_state="clear", check_job=None, check_retry_at=None)
        self.message_user(request, f"Проверено: {count}.")

    @admin.action(description="Проверка: снять вызов и вернуть монеты", permissions=["change"])
    def reject(self, request, queryset):
        for challenge in queryset:
            services.reject_challenge(challenge)
        self.message_user(request, "Вызовы сняты.")



from .models import Badge, WeeklyTop  # noqa: E402 - kept with its block


@admin.register(WeeklyTop)
class WeeklyTopAdmin(admin.ModelAdmin):
    """«Доска почёта» (spec E12.3): frozen snapshots, read-only."""
    list_display = ("week_start", "place", "trader", "profit", "resolved", "notified_at")
    list_filter = ("week_start",)
    list_select_related = ("trader",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    list_display = ("trader", "kind", "silent", "awarded_at")
    list_filter = ("kind", "silent")
    list_select_related = ("trader",)


from .models import ForecastBonus, HonorWeek  # noqa: E402 - kept with its block


@admin.register(HonorWeek)
class HonorWeekAdmin(admin.ModelAdmin):
    """Weeks the honor board was computed for, empty ones included: read-only."""
    list_display = ("week_start", "places", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ForecastBonus)
class ForecastBonusAdmin(admin.ModelAdmin):
    """Bonus for a forecast (spec E12.1): money moves only through services.py, so read-only."""
    list_display = ("trader", "day", "streak", "amount", "created_at")
    list_filter = ("day",)
    list_select_related = ("trader",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
