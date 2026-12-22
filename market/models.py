from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from . import lmsr


class Trader(models.Model):
    birth_date = models.DateField("Дата рождения", null=True, blank=True)
    city = models.CharField("Город", max_length=100, blank=True)
    workplace = models.CharField("Место работы", max_length=200, blank=True)
    education = models.CharField("Место учёбы", max_length=200, blank=True)
    bio = models.CharField("О себе", max_length=500, blank=True)
    show_companion = models.BooleanField(default=True)
    mascot = models.CharField(max_length=12, blank=True, default="", choices=[("vesta", "Веста"), ("klep", "Клёп"), ("fox", "Фокс")])
    telegram_chat_id = models.BigIntegerField(null=True, blank=True, unique=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="trader")
    name = models.CharField("имя", max_length=100)
    pseudonym = models.CharField("псевдоним", max_length=100)
    show_real_name = models.BooleanField("показывать имя", default=False)
    github_login = models.CharField("логин GitHub", max_length=100, null=True, blank=True)
    balance = models.DecimalField(
        "баланс", max_digits=14, decimal_places=2, default=Decimal(settings.START_BALANCE)
    )
    # Mini App profile. telegram_chat_id doubles as the Telegram user id (equal in private chats).
    telegram_username = models.CharField(max_length=64, blank=True)
    photo_url = models.URLField(max_length=500, blank=True)
    referral_code = models.CharField(max_length=16, unique=True, null=True, blank=True)
    referred_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="referrals")
    onboarded_at = models.DateTimeField(null=True, blank=True)
    # Category slugs picked in onboarding («Что тебе интересно?»), see CATEGORIES.
    interests = models.JSONField(default=list, blank=True)
    # Bot notification switches (spec E6.3), keyed by NOTIFY_KINDS; a missing key means «on».
    # "quiet": True — quiet mode (phase 3d): the bot sends only results with payouts and resolution steps.
    notify_prefs = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(null=True, blank=True, auto_now_add=True)

    class Meta:
        verbose_name = "участник"
        verbose_name_plural = "участники"

    def __str__(self) -> str:
        return self.name

    @property
    def display_name(self) -> str:
        return self.name if self.show_real_name else self.pseudonym


class FeedDismissal(models.Model):
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="feed_dismissals")
    question = models.ForeignKey("Question", on_delete=models.CASCADE, related_name="feed_dismissals")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trader", "question"], name="unique_feed_dismissal")]


class AuthorSubscription(models.Model):
    subscriber = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="author_subscriptions")
    author = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="author_followers")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["subscriber", "author"], name="unique_author_subscription"),
            models.CheckConstraint(condition=~Q(subscriber=models.F("author")), name="author_not_self"),
        ]


class ContactRestriction(models.Model):
    """A permanent block or a temporary pause after a declined friend request."""
    owner = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="contact_restrictions")
    target = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="restricted_by")
    blocked = models.BooleanField(default=False)
    allow_invites = models.BooleanField(default=True)
    allow_bets = models.BooleanField(default=True)
    allow_markets = models.BooleanField(default=True)
    allow_avatar = models.BooleanField(default=True)
    requests_after = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "target"], name="unique_contact_restriction"),
            models.CheckConstraint(condition=~Q(owner=models.F("target")), name="contact_not_self"),
        ]


class Friendship(models.Model):
    first = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="friendships_first")
    second = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="friendships_second")
    requested_by = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="friend_requests_sent")
    request_seen = models.BooleanField(default=False)
    views_by_first = models.PositiveBigIntegerField(default=0)
    views_by_second = models.PositiveBigIntegerField(default=0)
    accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["first", "second"], name="unique_friend_pair"),
            models.CheckConstraint(condition=Q(first__lt=models.F("second")), name="ordered_friend_pair"),
            models.CheckConstraint(condition=Q(requested_by=models.F("first")) | Q(requested_by=models.F("second")), name="friend_request_member"),
        ]


class MarketInvitation(models.Model):
    sender = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="invitations_sent")
    recipient = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="invitations_received")
    question = models.ForeignKey("Question", on_delete=models.CASCADE, related_name="friend_invitations")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sender", "recipient", "question"], name="unique_market_invitation")]
        ordering = ["-created_at", "-pk"]


class TelegramLink(models.Model):
    trader = models.OneToOneField(Trader, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()


class TelegramAuth(models.Model):
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    telegram_id = models.BigIntegerField(null=True)
    first_name = models.CharField(max_length=100, blank=True)
    consumed = models.BooleanField(default=False)


class BotRegistration(models.Model):
    chat_id = models.BigIntegerField(unique=True)
    name = models.CharField(max_length=100, blank=True)
    expires_at = models.DateTimeField()


class EmailVerification(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64, unique=True)
    email = models.EmailField()
    expires_at = models.DateTimeField()
    sent_at = models.DateTimeField(null=True)
    verified_at = models.DateTimeField(null=True)


class TelegramSiteLink(models.Model):
    trader = models.OneToOneField(Trader, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()


# Kinds of messages the bot posts into a closed chat (spec E8.4); the chat admin switches each off.
CHAT_POST_KINDS = [
    ("new_market", "Новые рынки"),
    ("results", "Итоги с фото"),
    ("weekly_top", "Топ-3 недели"),
]

# Bot message mode of a chat (spec E8.4, phase 3d), stored in Group.post_settings["mode"].
CHAT_POST_MODES = [
    ("quiet", "Тишина"),         # only answers to commands
    ("important", "Важное"),     # announced markets, their results, weekly top-3 (default)
    ("all", "Всё"),              # every new market and every result
]
CHAT_POST_MODE_DEFAULT = "important"


class Group(models.Model):
    """A private space. Old site groups have an owner; a Telegram chat (kind="chat", spec E8) has none."""
    name = models.CharField("Название", max_length=120)
    description = models.TextField("Описание", max_length=2000, blank=True)
    kind = models.CharField("Тип группы", max_length=12, choices=[("social", "Сообщество"), ("work", "Рабочая группа"), ("chat", "Чат Telegram")], default="social")
    owner = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_groups")
    created_at = models.DateTimeField(auto_now_add=True)
    # Telegram chat space (spec E8). Membership comes from getChatMember, not from requests and invitations.
    telegram_chat_id = models.BigIntegerField("ID чата в Telegram", null=True, blank=True, unique=True)
    # Random code for the link `startapp=chat_<code>`: never the chat ID.
    code = models.CharField("код ссылки", max_length=16, null=True, blank=True, unique=True)
    # False = frozen: the bot was removed or is not an admin. No new markets; open ones live to their outcome.
    bot_active = models.BooleanField("бот администратор", default=False)
    is_forum = models.BooleanField("чат с темами", default=False)
    member_count = models.PositiveIntegerField("участников (getChatMemberCount)", default=0)
    pinned_message_id = models.BigIntegerField(null=True, blank=True)
    # Admin's own creation price (CHAT_CREATION_COST_MIN..MAX); empty = by chat size.
    creation_cost = models.PositiveSmallIntegerField("своя цена создания", null=True, blank=True)
    # {"mode": one of CHAT_POST_MODES}; a missing key means CHAT_POST_MODE_DEFAULT.
    # Before phase 3d: {kind: bool} for CHAT_POST_KINDS — migration 0036 turned them into a mode.
    post_settings = models.JSONField("сообщения бота в чате", default=dict, blank=True)
    assist_enabled = models.BooleanField("ИИ-помощник", default=True)
    # The bot warned the chat that /market sends the replied message to the AI helper (spec E9.4).
    assist_warned_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_chat(self) -> bool:
        return self.kind == "chat"

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.name


class GroupMembership(models.Model):
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="memberships")
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="memberships")
    # "left" — only for chats: left or was removed from the Telegram chat, access is closed.
    status = models.CharField(max_length=12, choices=[("active", "Участник"), ("invited", "Приглашён"), ("requested", "Заявка"), ("left", "Вышел из чата")])
    created_at = models.DateTimeField(auto_now_add=True)
    # Chats: when getChatMember last confirmed the status; trusted for CHAT_MEMBER_CHECK_MINUTES.
    checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "trader"], name="unique_group_member")]


# Bot notification types a user can switch off in the profile (spec E6.3). Order = order in the settings screen.
NOTIFY_KINDS = [
    ("results", "Итоги и выплаты"),
    ("moves", "Сдвиги вероятности"),
    ("closing", "Скоро конец приёма прогнозов"),
    ("referral", "Награды за друзей"),
    ("creator", "Мои рынки"),
    ("badges", "Значки"),
]


class Notification(models.Model):
    """In-app inbox (Mini App «Уведомления»); every notification lands here regardless of bot settings."""
    recipient = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="notifications")
    title = models.CharField(max_length=120, blank=True, default="")
    text = models.CharField(max_length=500)
    kind = models.CharField(max_length=30, default="info")
    question = models.ForeignKey("Question", null=True, blank=True, on_delete=models.CASCADE)
    group = models.ForeignKey(Group, null=True, blank=True, on_delete=models.CASCADE)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    key = models.CharField(max_length=160, unique=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


CATEGORIES = [
    ("games", "Игры"),
    ("study", "Учёба"),
    ("tech", "Технологии"),
    ("sport", "Спорт"),
    ("fun", "Фан"),
]


class Question(models.Model):
    class Publication(models.TextChoices):
        PENDING = "pending", "Ожидает проверки"
        CHECKING = "checking", "Проверяется"
        APPROVED = "approved", "Опубликован"
        REVIEW = "review", "Нужна проверка модератора"
        REJECTED = "rejected", "Отклонён"
        ERROR = "error", "Проверка временно недоступна"

    publication_state = models.CharField(max_length=12, choices=Publication.choices, default=Publication.PENDING, db_index=True)
    publication_reason = models.CharField(max_length=40, blank=True)
    publication_hash = models.CharField(max_length=64, blank=True, editable=False)
    publication_job = models.UUIDField(null=True, editable=False)
    publication_attempts = models.PositiveSmallIntegerField(default=0, editable=False)
    publication_retry_at = models.DateTimeField(null=True, editable=False)
    # Closed chat markets are visible at once (publication_state stays "approved") and checked in the
    # background (spec E3, phase 3e). Empty for everything else.
    background_check = models.CharField("фоновая проверка", max_length=10, blank=True, default="", db_index=True,
                                        choices=[("pending", "Ждёт проверки"), ("checking", "Проверяется"),
                                                 ("clear", "Нарушений нет"), ("review", "Нужен модератор"),
                                                 ("error", "Проверка недоступна"), ("rejected", "Отклонён")])

    def save(self, *args, **kwargs):
        from django.db import transaction
        from .premoderation import CONTENT, prepare_save
        # Lock the root before editing any member of a multi-option family.
        # A moderation worker cannot approve an old snapshot between parent invalidation and child save.
        with transaction.atomic():
            root_id = self.parent_id or (self.pk if not self._state.adding else None)
            fields = kwargs.get("update_fields")
            content_write = self._state.adding or fields is None or bool(set(fields).intersection(CONTENT))
            if root_id and content_write:
                list(type(self).objects.select_for_update().filter(pk=root_id).values_list("pk", flat=True))
            prepare_save(self, kwargs)
            creating = self._state.adding
            super().save(*args, **kwargs)
            if creating and self.creator_id and self.accepting_entries:
                from .bot_notifications import author_market
                author_market(self)

    tracks_deadline = models.BooleanField("ДА означает выполнение в срок", default=False, help_text="Включает вопрос в панель рисков. Используйте, только если ДА означает выполнение задачи к дедлайну.")
    resolved_at = models.DateTimeField(null=True, blank=True)
    group = models.ForeignKey(Group, null=True, blank=True, on_delete=models.PROTECT, related_name="questions")
    class Kind(models.TextChoices):
        LMSR = "lmsr", "LMSR"
        LS = "ls_lmsr", "LS-LMSR"
        CPMM = "cpmm", "CPMM"
        POLL = "poll", "Анонимный опрос"
        NUMBER = "number", "Угадай число"
        MULTIPLE = "multiple", "Множественный выбор"

    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.LMSR)
    creator = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_questions")
    options = models.JSONField(default=list, blank=True)
    answer = models.JSONField(null=True, blank=True)
    number_min = models.DecimalField(max_digits=16, decimal_places=4, default=0)
    number_max = models.DecimalField(max_digits=16, decimal_places=4, default=100)
    tolerance = models.DecimalField(max_digits=16, decimal_places=4, default=0)
    alpha = models.FloatField(default=0.05)
    pool_yes = models.FloatField(default=200)
    pool_no = models.FloatField(default=200)

    @property
    def is_trading(self):
        return self.kind in (self.Kind.LMSR, self.Kind.LS, self.Kind.CPMM)

    @property
    def accepting_entries(self):
        from django.utils import timezone
        return self.publication_state == self.Publication.APPROVED and self.status == self.Status.OPEN and (not self.deadline or self.deadline > timezone.now())

    @property
    def display_state(self):
        if self.status == self.Status.ANNULLED:
            return "annulled"
        if self.status == self.Status.RESOLVED or (self.kind == self.Kind.POLL and self.status == self.Status.CLOSED):
            return "resolved"
        return "open" if self.accepting_entries else "closed"

    @property
    def state_label(self):
        return {"open": "Можно участвовать", "closed": "Ожидает результата",
                "resolved": "Завершён", "annulled": "Отменён"}[self.display_state]

    @property
    def result_label(self):
        if self.status == self.Status.ANNULLED:
            return "Ставки возвращены" if self.is_trading else "Вопрос отменён"
        if self.display_state != "resolved":
            return ""
        if self.is_trading:
            if not self.outcome and self.options:
                subs = list(self.submarkets.all().order_by("id")) if self.pk else []
                if subs:
                    parts = [f"{s.option_label or s.title}: {s.get_outcome_display()}" for s in subs if s.outcome]
                    return f"Итоги: {', '.join(parts)}" if parts else "Результаты опубликованы"
            return f"Итог: {self.get_outcome_display()}"
        if self.kind == self.Kind.NUMBER:
            return f"Ответ: {self.answer}"
        return "Результаты опубликованы"

    class Source(models.TextChoices):
        MANUAL = "manual", "Вручную"
        GITHUB = "github", "GitHub"
        ABTEST = "abtest", "A/B-тест"

    class Status(models.TextChoices):
        OPEN = "open", "Открыт"
        CLOSED = "closed", "Ставки закрыты"
        RESOLVED = "resolved", "Разрешён"
        ANNULLED = "annulled", "Аннулирован"

    class Outcome(models.TextChoices):
        YES = "yes", "ДА"
        NO = "no", "НЕТ"

    title = models.CharField("вопрос", max_length=300)
    resolution_criteria = models.TextField("критерий разрешения")
    source_type = models.CharField(
        "источник", max_length=20, choices=Source.choices, default=Source.MANUAL
    )
    source_ref = models.CharField("ссылка на источник", max_length=300, blank=True, default="")
    deadline = models.DateTimeField("дедлайн", null=True, blank=True)
    status = models.CharField("статус", max_length=20, choices=Status.choices, default=Status.OPEN)
    outcome = models.CharField(
        "исход", max_length=3, choices=Outcome.choices, null=True, blank=True
    )
    b = models.FloatField("параметр b", default=settings.LMSR_DEFAULT_B)
    q_yes = models.FloatField(default=0.0)
    q_no = models.FloatField(default=0.0)
    initial_prob = models.FloatField("начальная вероятность", default=0.5)
    category = models.CharField("категория", max_length=20, blank=True, default="")
    resolves_at = models.DateTimeField("итог станет известен", null=True, blank=True)
    # Money the creator put into the market maker; settled at resolution.
    subsidy = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    # Fees held in the market; split between the creator and burning at resolution, refunded on cancel.
    fee_pool = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    hidden_at = models.DateTimeField("скрыт до решения модератора", null=True, blank=True)
    moderation_hidden = models.BooleanField("скрыт модератором", default=False)
    refund_compensation = models.DecimalField("компенсация платформы при отмене", max_digits=14, decimal_places=2, default=Decimal(0))
    # Client-generated key of the create request: a repeated POST /api/markets returns this market.
    request_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="submarkets",
        verbose_name="родительский рынок",
    )
    option_label = models.CharField("название варианта", max_length=120, blank=True, default="")

    # Resolution by the creator in the bot (spec E4).
    class Resolution(models.TextChoices):
        NONE = "", "Итог не указан"
        PENDING = "pending", "Окно спора"
        DISPUTED = "disputed", "Спор у модератора"
        FINAL = "final", "Завершено"

    resolution_state = models.CharField("разрешение", max_length=10, choices=Resolution.choices, blank=True, default="")
    proposed_outcome = models.CharField("итог от создателя", max_length=6, blank=True, default="",
                                        choices=[("yes", "ДА"), ("no", "НЕТ"), ("cancel", "Отменить рынок")])
    evidence = models.FileField("доказательство", upload_to="evidence/%Y/%m/", blank=True)
    evidence_file_id = models.CharField(max_length=200, blank=True, default="")
    evidence_note = models.CharField("подпись или ссылка", max_length=500, blank=True, default="")
    proposed_at = models.DateTimeField(null=True, blank=True)
    # Who stated the outcome: the creator, or a participant when the creator stayed silent (phase 3d).
    proposed_by = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="proposed_outcomes", verbose_name="итог указал")
    # A participant's stake on the outcome (PROPOSAL_BOND); 0 for the creator.
    proposal_bond = models.DecimalField("залог за итог", max_digits=14, decimal_places=2, default=Decimal(0))
    dispute_until = models.DateTimeField("окно спора до", null=True, blank=True)
    # On dispute the outcome's author is asked for proof (EVIDENCE_HOURS, one reminder).
    evidence_requested_at = models.DateTimeField("запрошено доказательство", null=True, blank=True)
    evidence_reminded_at = models.DateTimeField(null=True, blank=True)
    creator_at_fault = models.BooleanField("создатель ошибся", default=False)
    # Bot bookkeeping, so the worker never repeats a message.
    asked_at = models.DateTimeField(null=True, blank=True)
    reminders_sent = models.PositiveSmallIntegerField(default=0)
    # «Автор не указал итог. Знаешь, чем закончилось?» went to the participants.
    participants_asked_at = models.DateTimeField(null=True, blank=True)
    # Closed chat (spec E8.4, phase 3d): the creator ticked «Объявить в чате» or made it from a chat message;
    # `announced_at` — when the bot queued the announcement (results go only for announced markets).
    announce = models.BooleanField("объявить в чате", default=False)
    announced_at = models.DateTimeField("объявлен в чате", null=True, blank=True)
    # Outcome from AI for public events (spec E4, phase 3e). `ai_check` — the creator kept «Итог проверит ИИ»;
    # `ai_state`: "" not looked yet, checking, proposed (a sure answer), none (not found, failed or too late).
    ai_check = models.BooleanField("итог проверит ИИ", default=False)
    ai_source = models.CharField("источник для ИИ", max_length=120, blank=True, default="")
    ai_state = models.CharField(max_length=10, blank=True, default="", db_index=True,
                                choices=[("checking", "Ищет"), ("proposed", "Предложил"), ("none", "Не нашёл")])
    ai_outcome = models.CharField(max_length=3, blank=True, default="", choices=[("yes", "ДА"), ("no", "НЕТ")])
    ai_evidence_url = models.URLField("ссылка от ИИ", max_length=500, blank=True, default="")
    ai_reason = models.CharField(max_length=300, blank=True, default="")
    ai_attempts = models.PositiveSmallIntegerField(default=0)
    ai_lease_until = models.DateTimeField(null=True, blank=True)
    ai_checked_at = models.DateTimeField(null=True, blank=True)
    # The creator stayed silent and AI's proposal became the stated outcome: there is no author (proposed_by).
    proposed_by_ai = models.BooleanField("итог предложил ИИ", default=False)
    results_sent_at = models.DateTimeField(null=True, blank=True)
    conflicted_traders = models.ManyToManyField(
        Trader, blank=True, related_name="conflicted_questions", verbose_name="конфликт интересов"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "вопрос"
        verbose_name_plural = "вопросы"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_type", "source_ref"],
                condition=~Q(source_ref=""),
                name="uniq_question_source",
            )
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def prob(self) -> float:
        """Current YES price."""
        from .mechanisms import probability
        return probability(self, self.q_yes, self.q_no)


class Submission(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="submissions")
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="submissions")
    value = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["question", "trader"], name="unique_submission")]


class Position(models.Model):
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="positions")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="positions")
    yes_shares = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal(0))
    no_shares = models.DecimalField(max_digits=16, decimal_places=6, default=Decimal(0))
    spent = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    yes_spent = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    no_spent = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))

    class Meta:
        verbose_name = "позиция"
        verbose_name_plural = "позиции"
        constraints = [
            models.UniqueConstraint(fields=["trader", "question"], name="uniq_position")
        ]

    def __str__(self) -> str:
        return f"{self.trader} / {self.question_id}"


class Trade(models.Model):
    friends_counted = models.BooleanField(default=False)
    friends_shared_at = models.DateTimeField(null=True, blank=True)
    request_key = models.UUIDField(null=True, blank=True, unique=True)
    requested_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    class Side(models.TextChoices):
        YES = "yes", "ДА"
        NO = "no", "НЕТ"

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="trades")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="trades")
    side = models.CharField(max_length=3, choices=Side.choices)
    # Negative shares/cost mean a sale.
    shares = models.DecimalField(max_digits=16, decimal_places=6)
    # Coins that left (+) or reached (-) the trader's balance, fee included.
    cost = models.DecimalField(max_digits=14, decimal_places=2)
    fee = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    prob_before = models.FloatField()
    prob_after = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "сделка"
        verbose_name_plural = "сделки"
        ordering = ["created_at", "id"]


class MarketSubscription(models.Model):
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="market_subscriptions")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="subscriptions")
    last_probability = models.FloatField(null=True)
    last_alert_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trader", "question"], name="unique_market_subscription")]


class MarketNotifyLevel(models.Model):
    """The bell on the market card (spec E6.3, phase 3d): a trader's own level for one market.

    Only explicit choices are stored. Without a row the level is derived: starred → all,
    a position → result, otherwise none (see `market/notify_levels.py`).
    """
    class Level(models.TextChoices):
        ALL = "all", "Всё"
        RESULT = "result", "Только итог"
        NONE = "none", "Ничего"

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="notify_levels")
    # Always the root market (an option's parent).
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="notify_levels")
    level = models.CharField(max_length=6, choices=Level.choices)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trader", "question"], name="unique_market_notify_level")]


class PurchaseConfirmation(models.Model):
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64, unique=True)
    side = models.CharField(max_length=3)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    snapshot = models.JSONField()
    expires_at = models.DateTimeField()
    trade = models.OneToOneField(Trade, null=True, on_delete=models.CASCADE)


class DailyReward(models.Model):
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="daily_rewards")
    day = models.DateField()
    coins = models.DecimalField(max_digits=8, decimal_places=2, default=5)
    xp = models.PositiveSmallIntegerField(default=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trader", "day"], name="unique_daily_reward")]


class Payout(models.Model):
    class Kind(models.TextChoices):
        PAYOUT = "payout", "Выплата"
        REFUND = "refund", "Возврат"

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="payouts")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="payouts")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PAYOUT)

    class Meta:
        verbose_name = "выплата"
        verbose_name_plural = "выплаты"


class LedgerEntry(models.Model):
    """Every balance change, for the operation history and the economy dashboard."""

    class Kind(models.TextChoices):
        STARTER = "starter", "Стартовый пакет"
        DAILY = "daily", "Бонус дня"
        INSURANCE = "insurance", "Страховка"
        REFERRAL = "referral", "Награда за друга"
        BUY = "buy", "Прогноз"
        SELL = "sell", "Продажа"
        PAYOUT = "payout", "Выплата"
        REFUND = "refund", "Возврат"
        CREATION = "creation", "Создание рынка"
        SUBSIDY_RETURN = "subsidy_return", "Возврат за создание рынка"
        CREATOR_FEE = "creator_fee", "Комиссия создателю"
        DISPUTE = "dispute", "Спор"
        DISPUTE_REFUND = "dispute_refund", "Спор признан"
        PROPOSAL_BOND = "proposal_bond", "Залог за итог"
        PROPOSAL_BOND_REFUND = "proposal_refund", "Залог за итог вернули"
        PROPOSER_FEE = "proposer_fee", "Комиссия за итог"
        CHALLENGE_STAKE = "challenge_stake", "Ставка в вызове"
        CHALLENGE_PAYOUT = "challenge_payout", "Выигрыш в вызове"
        CHALLENGE_REFUND = "challenge_refund", "Возврат ставки в вызове"
        CHALLENGE_DISPUTE = "challenge_dispute", "Спор в вызове"
        CHALLENGE_DISPUTE_BACK = "challenge_disp_back", "Спор в вызове признан"
        WHEEL = "wheel", "Колесо дня"
        FORECAST = "forecast", "Бонус за прогноз"

    # Coins that appear from nothing; excluded from profit in the rating.
    BONUS_KINDS = (Kind.STARTER, Kind.DAILY, Kind.INSURANCE, Kind.REFERRAL, Kind.WHEEL, Kind.FORECAST)
    # 1-on-1 challenges (spec E11) stay out of the rating and statistics: two people could pump each other.
    CHALLENGE_KINDS = (Kind.CHALLENGE_STAKE, Kind.CHALLENGE_PAYOUT, Kind.CHALLENGE_REFUND,
                       Kind.CHALLENGE_DISPUTE, Kind.CHALLENGE_DISPUTE_BACK)

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="ledger")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    balance_after = models.DecimalField(max_digits=14, decimal_places=2)
    challenge = models.ForeignKey("Challenge", null=True, blank=True, on_delete=models.SET_NULL, related_name="ledger")
    question = models.ForeignKey(Question, null=True, blank=True, on_delete=models.SET_NULL, related_name="ledger")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "операция"
        verbose_name_plural = "операции"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["trader"], condition=Q(kind="starter"), name="one_starter_pack"),
        ]


class MarketComplaint(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает проверки"
        UPHELD = "upheld", "Подтверждена"
        DISMISSED = "dismissed", "Отклонена"

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="complaints")
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="complaints")
    reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "жалоба"
        verbose_name_plural = "жалобы"
        constraints = [models.UniqueConstraint(fields=["question", "trader"], name="one_complaint_per_trader")]


class ModerationAction(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="moderation_actions")
    action = models.CharField(max_length=12, choices=[("hide", "Скрыть"), ("cancel", "Отменить с возвратом"), ("dismiss", "Отклонить жалобы"), ("restore", "Вернуть в ленту")])
    actor = models.CharField(max_length=80)
    complaint_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "решение модератора"
        verbose_name_plural = "решения модераторов"


class ModerationDelivery(models.Model):
    complaint = models.ForeignKey(MarketComplaint, on_delete=models.CASCADE, related_name="moderation_deliveries")
    admin_id = models.PositiveBigIntegerField()
    sent_at = models.DateTimeField(null=True, blank=True)
    next_attempt = models.DateTimeField(default=timezone.now, db_index=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["complaint", "admin_id"], name="one_moderation_delivery")]


class ModerationBotState(models.Model):
    token_fingerprint = models.CharField(max_length=64, primary_key=True)
    offset = models.BigIntegerField(default=0)


class ModerationContact(models.Model):
    telegram_id = models.PositiveBigIntegerField(primary_key=True)
    username = models.CharField(max_length=100, blank=True)
    name = models.CharField(max_length=300, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-last_seen', '-telegram_id']
        verbose_name_plural = 'обращения к боту модерации'


class ModerationPanel(models.Model):
    token_fingerprint = models.CharField(max_length=64)
    admin_id = models.PositiveBigIntegerField()
    message_id = models.BigIntegerField(null=True, blank=True)
    notice_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['token_fingerprint', 'admin_id'], name='one_moderation_panel')]


class PublicationDecision(models.Model):
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="publication_decisions")
    content_hash = models.CharField(max_length=64)
    decision = models.CharField(max_length=12)
    reason = models.CharField(max_length=40)
    actor = models.CharField(max_length=80)
    model = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PublicationDelivery(models.Model):
    decision = models.ForeignKey(PublicationDecision, on_delete=models.CASCADE, related_name="deliveries")
    admin_id = models.PositiveBigIntegerField()
    token_fingerprint = models.CharField(max_length=64)
    sent_at = models.DateTimeField(null=True, blank=True)
    next_attempt = models.DateTimeField(default=timezone.now, db_index=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["decision", "admin_id", "token_fingerprint"], name="one_publication_delivery")]


class Event(models.Model):
    """Product analytics (spec E7): one row per user action, read by BI without personal data."""
    trader = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.SET_NULL, related_name="events")
    name = models.CharField(max_length=40, db_index=True)
    props = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "событие"
        indexes = [models.Index(fields=["trader", "name", "created_at"], name="event_trader_name_time")]
        verbose_name_plural = "события"
        ordering = ["-created_at", "-id"]


class Dispute(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="disputes")
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="disputes")
    stake = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=500, blank=True)
    upheld = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "спор"
        verbose_name_plural = "споры"
        constraints = [models.UniqueConstraint(fields=["question", "trader"], name="one_dispute_per_trader")]


class DisputeDecision(models.Model):
    question = models.OneToOneField(Question, on_delete=models.CASCADE, related_name='dispute_decision')
    decision = models.CharField(max_length=10)
    actor = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)


class DisputeDelivery(models.Model):
    dispute = models.ForeignKey(Dispute, on_delete=models.CASCADE, related_name='moderation_deliveries')
    admin_id = models.PositiveBigIntegerField()
    sent_at = models.DateTimeField(null=True, blank=True)
    next_attempt = models.DateTimeField(default=timezone.now, db_index=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['dispute', 'admin_id'], name='one_dispute_delivery')]


class ResolutionDraft(models.Model):
    """The creator's unfinished outcome dialog in the bot; one per creator, survives bot restarts."""
    class Stage(models.TextChoices):
        EVIDENCE = "evidence", "ждём доказательство"
        PREVIEW = "preview", "предпросмотр"

    trader = models.OneToOneField(Trader, on_delete=models.CASCADE, related_name="resolution_draft")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="resolution_drafts")
    outcome = models.CharField(max_length=10)
    stage = models.CharField(max_length=10, choices=Stage.choices, default=Stage.EVIDENCE)
    evidence = models.FileField(upload_to="evidence/drafts/", blank=True)
    evidence_file_id = models.CharField(max_length=200, blank=True, default="")
    # Telegram can't reuse a document's file_id in sendPhoto, so remember what was sent.
    evidence_is_document = models.BooleanField(default=False)
    note = models.CharField(max_length=500, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "черновик итога"
        verbose_name_plural = "черновики итогов"


class BotMessage(models.Model):
    """Outbox of bot notifications (spec E6.3).

    The worker sends queued rows honouring the user's switches, the daily cap and quiet hours,
    so a Telegram failure never rolls back money and nothing is sent twice (`key` is unique).
    """
    class Status(models.TextChoices):
        QUEUED = "queued", "в очереди"
        SENT = "sent", "отправлено"
        SKIPPED = "skipped", "пропущено"
        FAILED = "failed", "ошибка"

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="bot_messages")
    # One of NOTIFY_KINDS.
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=160, unique=True)
    text = models.TextField()
    # Extra sendMessage parameters: reply_markup, message_effect_id, ...
    payload = models.JSONField(default=dict, blank=True)
    question = models.ForeignKey(Question, null=True, blank=True, on_delete=models.CASCADE, related_name="bot_messages")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    send_after = models.DateTimeField(db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "сообщение бота"
        verbose_name_plural = "сообщения бота"
        ordering = ["send_after", "id"]


class ReferralReward(models.Model):
    """Reward for an invited friend who made REFERRAL_PREDICTIONS predictions in different markets (spec E5).

    One row per friend, ever. `granted=False` records that the referrer's monthly cap was reached
    and nobody was paid, so the check is not repeated.
    """
    friend = models.OneToOneField(Trader, on_delete=models.CASCADE, related_name="referral_reward")
    referrer = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="referral_rewards")
    granted = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "награда за друга"
        verbose_name_plural = "награды за друзей"


class ChartAnimation(models.Model):
    """Rendered 7-day probability animation for the bot (spec E6.2), cached per market and hour."""
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="chart_animations")
    hour = models.DateTimeField()
    file = models.FileField(upload_to="charts/", blank=True)
    # Telegram file_id after the first upload; later sends reuse it instead of the file.
    file_id = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["question", "hour"], name="one_chart_per_market_hour")]


class ChatPost(models.Model):
    """Outbox of bot messages to a closed chat (spec E8.4): at most CHAT_DAILY_POSTS a Moscow day per chat.

    Like BotMessage: the worker sends queued rows, `key` is unique so nothing goes out twice,
    and a Telegram failure never rolls back money.
    """
    class Status(models.TextChoices):
        QUEUED = "queued", "в очереди"
        SENT = "sent", "отправлено"
        SKIPPED = "skipped", "пропущено"
        FAILED = "failed", "ошибка"

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="posts")
    # One of CHAT_POST_KINDS.
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=160, unique=True)
    # Bot API method: sendMessage, or sendPhoto for a result with its evidence.
    method = models.CharField(max_length=20, default="sendMessage")
    text = models.TextField()
    # Extra parameters of the method: reply_markup, photo, reply_parameters, ...
    payload = models.JSONField(default=dict, blank=True)
    question = models.ForeignKey(Question, null=True, blank=True, on_delete=models.CASCADE, related_name="chat_posts")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    send_after = models.DateTimeField(db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "сообщение в чат"
        verbose_name_plural = "сообщения в чаты"
        ordering = ["send_after", "id"]


class MarketDraft(models.Model):
    """A market prepared from a chat message by /market (spec E9.4): preview in the chat, `Создать` there
    or `Изменить` in the Mini App (`startapp=draft_<code>`). Only the caller may use it; lives CHAT_DRAFT_HOURS.
    """
    code = models.CharField(max_length=16, unique=True)
    # A feed draft (spec E9.6) has no trader until someone on the team presses `Создать`, and no group.
    trader = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.CASCADE, related_name="market_drafts")
    group = models.ForeignKey(Group, null=True, blank=True, on_delete=models.CASCADE, related_name="market_drafts")
    # Feed drafts (spec E9.6, phase 3f): prepared daily by the model with web search, offered in the moderation bot.
    feed = models.BooleanField(default=False, db_index=True)
    ai_source = models.CharField(max_length=120, blank=True, default="")   # goes to Question.ai_source
    source_url = models.URLField(max_length=500, blank=True, default="")   # a link from the search results
    # The story that prompted the question can differ from the source that will settle it.
    # NULL keeps ordinary drafts independent. Replaying a feed cannot offer the same article twice.
    news_url = models.URLField(max_length=500, null=True, blank=True, unique=True)
    news_headline = models.CharField(max_length=240, blank=True, default="")
    news_published_at = models.DateTimeField(null=True, blank=True)
    news_interest = models.JSONField(default=dict, blank=True)  # six components at selection time and total
    # {moderator chat id: message id} of the previews, edited after `Создать` / `Пропустить`.
    offered = models.JSONField(default=dict, blank=True)
    skipped_at = models.DateTimeField(null=True, blank=True)
    skipped_by = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # The message the command replied to: the announcement goes as a reply to it.
    source_text = models.TextField(blank=True, default="")
    source_message_id = models.BigIntegerField(null=True, blank=True)
    thread_id = models.BigIntegerField(null=True, blank=True)
    # The bot's preview message in the chat, edited after `Создать`.
    preview_message_id = models.BigIntegerField(null=True, blank=True)
    # Fields as the helper filled them; without the helper only `title` (the message text).
    assisted = models.BooleanField(default=False)
    title = models.CharField(max_length=240, blank=True, default="")
    criteria = models.TextField(blank=True, default="")
    category = models.CharField(max_length=20, blank=True, default="")
    closes_at = models.DateTimeField(null=True, blank=True)
    resolves_at = models.DateTimeField(null=True, blank=True)
    options = models.JSONField(default=list, blank=True)
    # The price on the `Создать` button: the market is created only at this price (the admin or chat size may move it).
    shown_cost = models.PositiveSmallIntegerField(null=True, blank=True)
    # The market made from it (from the chat or the Mini App); a second `Создать` returns it.
    question = models.OneToOneField(Question, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="chat_draft")
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "черновик рынка из чата"
        verbose_name_plural = "черновики рынков из чата"


class ChatDisputeReview(models.Model):
    """A dispute on a chat market decided by the chat's admins (spec E8.6).

    The first admin decision is final. No eligible admin, no reachable admin or no decision within
    CHAT_DISPUTE_HOURS -> `escalated_at` is set and the project team decides in the admin site.
    """
    question = models.OneToOneField(Question, on_delete=models.CASCADE, related_name="chat_review")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="dispute_reviews")
    created_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField()
    # Messages sent to admins: [{"trader": id, "chat_id": int, "message_id": int}], to edit them after the decision.
    messages = models.JSONField(default=list, blank=True)
    decided_by = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.SET_NULL, related_name="chat_decisions")
    decision = models.CharField(max_length=6, blank=True, default="", choices=[("yes", "ДА"), ("no", "НЕТ"), ("cancel", "Отменить рынок")])
    decided_at = models.DateTimeField(null=True, blank=True)
    escalated_at = models.DateTimeField("передан команде", null=True, blank=True)

    class Meta:
        verbose_name = "спор в чате"
        verbose_name_plural = "споры в чатах"



class BotJob(models.Model):
    """Durable immediate Telegram work, separate from rate-limited notifications."""

    class Kind(models.TextChoices):
        MESSAGE = 'message', 'сообщение'
        CHART = 'chart', 'график'

    class Status(models.TextChoices):
        QUEUED = 'queued', 'в очереди'
        RUNNING = 'running', 'в работе'
        DONE = 'done', 'готово'
        FAILED = 'failed', 'ошибка'
        SKIPPED = 'skipped', 'пропущено'

    key = models.CharField(max_length=200, unique=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name='bot_jobs')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='bot_jobs')
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    available_at = models.DateTimeField(default=timezone.now)
    lease_until = models.DateTimeField(null=True, blank=True)
    lease_token = models.UUIDField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=['status', 'available_at'], name='bot_job_ready_idx')]


class Challenge(models.Model):
    """A 1-on-1 bet between two people by a link (spec E11). Not a market: no price, no market maker,
    no feed. All money moves through `market/services.py`."""

    class Status(models.TextChoices):
        OPEN = "open", "Ждёт соперника"
        ACTIVE = "active", "Идёт"
        DISPUTED = "disputed", "Спор у модератора"
        FINISHED = "finished", "Завершён"
        CANCELLED = "cancelled", "Отменён"

    SIDES = [("yes", "ДА"), ("no", "НЕТ")]
    ANSWERS = [("yes", "ДА"), ("no", "НЕТ"), ("cancel", "Отменить")]

    code = models.CharField(max_length=24, unique=True)
    author = models.ForeignKey(Trader, on_delete=models.PROTECT, related_name="challenges_made")
    opponent = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="challenges_accepted")
    title = models.CharField("вопрос", max_length=120)
    criteria = models.TextField("как определяем результат", max_length=2000)
    side = models.CharField("сторона автора", max_length=3, choices=SIDES)
    stake = models.DecimalField("ставка каждого", max_digits=14, decimal_places=2)
    resolves_at = models.DateTimeField("дата итога")
    expires_at = models.DateTimeField("принять до")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    request_key = models.CharField(max_length=64, blank=True, default="")

    # Forbidden topics are checked in the background, as for chat markets (premoderation.classify).
    check_state = models.CharField(max_length=10, default="pending", db_index=True,
                                   choices=[("pending", "Ждёт проверки"), ("checking", "Проверяется"),
                                            ("clear", "Нарушений нет"), ("review", "Нужен модератор"),
                                            ("error", "Проверка недоступна"), ("rejected", "Отклонён")])
    check_reason = models.CharField(max_length=40, blank=True, default="")
    check_job = models.UUIDField(null=True, blank=True, editable=False)
    check_attempts = models.PositiveSmallIntegerField(default=0, editable=False)
    check_retry_at = models.DateTimeField(null=True, blank=True, editable=False)

    # What each of the two said; `answer_until` — the deadline for the second one to answer.
    author_answer = models.CharField(max_length=6, blank=True, default="", choices=ANSWERS)
    opponent_answer = models.CharField(max_length=6, blank=True, default="", choices=ANSWERS)
    answer_until = models.DateTimeField(null=True, blank=True)
    asked_at = models.DateTimeField(null=True, blank=True)

    # Answers differ: the second one pays DISPUTE_COST, both have EVIDENCE_HOURS for proof (one reminder).
    disputed_by = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="challenges_disputed")
    dispute_stake = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    proof_until = models.DateTimeField(null=True, blank=True)
    proof_reminded_at = models.DateTimeField(null=True, blank=True)
    # Kept here, not as a Telegram file_id: the moderator sees it in the admin.
    author_proof = models.FileField(upload_to="evidence/challenges/%Y/%m/", blank=True)
    author_proof_note = models.CharField(max_length=500, blank=True, default="")
    opponent_proof = models.FileField(upload_to="evidence/challenges/%Y/%m/", blank=True)
    opponent_proof_note = models.CharField(max_length=500, blank=True, default="")
    complaint = models.CharField("жалоба", max_length=300, blank=True, default="")

    outcome = models.CharField(max_length=6, blank=True, default="", choices=ANSWERS)
    winner = models.ForeignKey(Trader, null=True, blank=True, on_delete=models.PROTECT,
                               related_name="challenges_won")
    payout = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    burned = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal(0))
    # agreed, timeout, moderator, both_cancelled, silent, expired, withdrawn, rejected
    closed_reason = models.CharField(max_length=16, blank=True, default="")
    decided_by = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "вызов 1 на 1"
        verbose_name_plural = "вызовы 1 на 1"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["author", "request_key"], condition=~Q(request_key=""),
                                    name="one_challenge_per_request_key"),
        ]
        indexes = [models.Index(fields=["status", "resolves_at"], name="challenge_due_idx")]

    def __str__(self) -> str:
        return self.title


class WheelSpin(models.Model):
    """«Колесо дня» (spec E12.2): one free spin per Moscow day after a prediction; the server picks the prize."""

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="wheel_spins")
    day = models.DateField()
    prize = models.DecimalField(max_digits=8, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "вращение колеса"
        verbose_name_plural = "вращения колеса"
        constraints = [models.UniqueConstraint(fields=["trader", "day"], name="one_wheel_spin_per_day")]


class WeeklyTop(models.Model):
    """«Доска почёта» (spec E12.3): the top-3 of a week by profit, frozen on Monday and never recomputed.

    `week_start` is the Monday (Moscow) of the ranked week; the frame shows through the week after it.
    """

    week_start = models.DateField()
    place = models.PositiveSmallIntegerField()
    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="honor_places")
    profit = models.DecimalField(max_digits=14, decimal_places=2)
    resolved = models.PositiveSmallIntegerField(default=0)
    notified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "место на доске почёта"
        verbose_name_plural = "доска почёта"
        ordering = ["-week_start", "place"]
        constraints = [
            models.UniqueConstraint(fields=["week_start", "place"], name="one_honor_place_per_week"),
            models.UniqueConstraint(fields=["week_start", "trader"], name="one_honor_trader_per_week"),
        ]


class Badge(models.Model):
    """A badge (spec E12.4): given once per kind, never for coins. Keys match docs/mockups/oracle/ArtBadges."""

    class Kind(models.TextChoices):
        FIRST = "first", "Первая кровь"
        PROPHET = "prophet", "Пророк"
        AGAINST = "against", "Против толпы"
        JUDGE = "judge", "Честный судья"
        LEADER = "leader", "Заводила"
        DUEL = "duel", "Дуэлянт"
        OPTIMIST = "optimist", "Оптимист"

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="badges")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    # The market that completed the badge, when there is one; never shown to others (it would reveal a side).
    question = models.ForeignKey(Question, null=True, blank=True, on_delete=models.SET_NULL, related_name="badges")
    # Given for the past at launch: no inbox entry and no bot message (spec E12.4).
    silent = models.BooleanField(default=False)
    awarded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "значок"
        verbose_name_plural = "значки"
        ordering = ["awarded_at", "id"]
        constraints = [models.UniqueConstraint(fields=["trader", "kind"], name="one_badge_per_kind")]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} — {self.trader}"


class ForecastBonus(models.Model):
    """Bonus for the first purchase of a Moscow day (spec E12.1, phase 3f): one per trader and day."""

    trader = models.ForeignKey(Trader, on_delete=models.CASCADE, related_name="forecast_bonuses")
    day = models.DateField()
    streak = models.PositiveSmallIntegerField()   # which day of the run this is
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    trade = models.OneToOneField(Trade, null=True, blank=True, on_delete=models.SET_NULL, related_name="forecast_bonus")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "бонус за прогноз"
        verbose_name_plural = "бонусы за прогноз"
        constraints = [models.UniqueConstraint(fields=["trader", "day"], name="one_forecast_bonus_per_day")]


class HonorWeek(models.Model):
    """A week the honor board has been computed for (spec E12.3), even an empty one: never recomputed."""

    week_start = models.DateField(unique=True)   # the Monday (Moscow) of the ranked week
    places = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "неделя доски почёта"
        verbose_name_plural = "недели доски почёта"


class MarketSticker(models.Model):
    """A market's sticker in the bot's live pack (MARKET_STICKERS_*, market/market_stickers.py): what was drawn and
    the sticker's file in Telegram, to replace it in place when the price moves."""
    question = models.OneToOneField(Question, on_delete=models.CASCADE, related_name="sticker")
    file_id = models.CharField(max_length=255)
    file_unique_id = models.CharField(max_length=128)
    prob = models.FloatField()                                  # the YES chance on the sticker
    result = models.CharField(max_length=10, blank=True)        # "" while live; "yes", "no" once the outcome is in
    drawn_at = models.DateTimeField()

    class Meta:
        verbose_name = "стикер рынка"
        verbose_name_plural = "стикеры рынков"
