from urllib.parse import urlsplit
from django.db import models
from market.models import CATEGORIES


class GitHubRepo(models.Model):
    allow_private = models.BooleanField("Доступ серверным токеном одобрен администратором", default=False)
    group = models.ForeignKey("market.Group", null=True, blank=True, on_delete=models.CASCADE, related_name="repositories")
    owner = models.CharField(max_length=100)
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["owner", "name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name", "group"], name="unique_group_repo"),
            models.UniqueConstraint(fields=["owner", "name"], condition=models.Q(group__isnull=True), name="unique_public_repo"),
        ]

    def __str__(self) -> str:
        return f"{self.owner}/{self.name}"


class NewsArticle(models.Model):
    """Imported headline/summary and the outcome of trying to generate a market."""

    class Status(models.TextChoices):
        NEW = "new", "Новая"
        CREATED = "created", "Рынок создан"
        SKIPPED = "skipped", "Пропущена"
        ERROR = "error", "Ошибка генерации"

    fingerprint = models.CharField(max_length=64, unique=True, editable=False)
    url = models.URLField(max_length=2000)
    feed_url = models.URLField(max_length=2000)
    source_name = models.CharField("источник", max_length=120, blank=True, default="")
    category = models.CharField("категория", max_length=20, choices=CATEGORIES, blank=True, default="", db_index=True)
    image_url = models.URLField("обложка", max_length=2000, blank=True, default="")
    title = models.CharField(max_length=500)
    summary = models.TextField(blank=True)
    ai_summary = models.TextField("выжимка ИИ", blank=True, default="")
    ai_tags = models.JSONField("теги ИИ", default=list, blank=True)
    ai_enriched_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField()
    imported_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=50, blank=True)
    question = models.OneToOneField("market.Question", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="news_article")

    class Meta:
        ordering = ["-published_at", "-pk"]
        verbose_name = "новость"
        verbose_name_plural = "новости"

    @property
    def source_host(self) -> str:
        host = (urlsplit(self.url or self.feed_url).hostname or "").lower()
        return host[4:] if host.startswith("www.") else host

    @property
    def display_source(self) -> str:
        return self.source_name or self.source_host or "Новости"

    def __str__(self):
        return self.title


class NewsInteraction(models.Model):
    """User feedback on a news card for Zen-style personalization (likes, dislikes, opens, hides)."""

    class Reaction(models.TextChoices):
        NONE = "", "Нет"
        LIKE = "like", "Интересно"
        DISLIKE = "dislike", "Не интересно"

    trader = models.ForeignKey("market.Trader", on_delete=models.CASCADE, related_name="news_interactions")
    article = models.ForeignKey(NewsArticle, on_delete=models.CASCADE, related_name="interactions")
    reaction = models.CharField(max_length=10, choices=Reaction.choices, blank=True, default="")
    opened_at = models.DateTimeField(null=True, blank=True)
    dismissed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["trader", "article"], name="unique_news_interaction"),
        ]
        verbose_name = "реакция на новость"
        verbose_name_plural = "реакции на новости"


class NewsSourceMute(models.Model):
    """A news source host muted by a user («Скрыть источник»)."""

    trader = models.ForeignKey("market.Trader", on_delete=models.CASCADE, related_name="muted_news_sources")
    source_host = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["trader", "source_host"], name="unique_news_source_mute"),
        ]
        verbose_name = "скрытый источник новостей"
        verbose_name_plural = "скрытые источники новостей"
