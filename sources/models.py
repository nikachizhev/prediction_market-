from django.db import models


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
    title = models.CharField(max_length=500)
    summary = models.TextField(blank=True)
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

    def __str__(self):
        return self.title
