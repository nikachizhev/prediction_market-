from django.contrib import admin
from .models import GitHubRepo, NewsArticle


@admin.register(GitHubRepo)
class GitHubRepoAdmin(admin.ModelAdmin):
    list_display = ("owner", "name", "group", "allow_private")
    list_filter = ("allow_private",)
    search_fields = ("owner", "name", "group__name")


@admin.register(NewsArticle)
class NewsArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "source_name", "category", "published_at", "status", "reason", "attempts", "question")
    list_filter = ("status", "category", "feed_url")
    search_fields = ("title", "url", "source_name")
    readonly_fields = tuple(field.name for field in NewsArticle._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
