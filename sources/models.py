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


class TelegramNewsPost(models.Model):
    """Short-lived editorial inbox. Never store the raw update, author or forwarding moderator."""
    channel_id = models.BigIntegerField()
    message_id = models.BigIntegerField()
    username = models.CharField(max_length=32)
    published_at = models.DateTimeField(db_index=True)
    version_at = models.DateTimeField()
    title = models.CharField(max_length=240)
    summary = models.CharField(max_length=350, blank=True)
    ai_allowed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["channel_id", "message_id"], name="unique_telegram_news_post"),
        ]
