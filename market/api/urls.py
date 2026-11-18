from django.urls import path

from . import assist_views, brag_views, challenge_views, chat_views, create_help_views, draft_views, views

app_name = "api"

urlpatterns = [
    path("publication-drafts", views.publication_drafts, name="publication_drafts"),
    path("session", views.session, name="session"),
    path("me", views.me, name="me"),
    path("categories", views.categories, name="categories"),
    path("markets", views.markets, name="markets"),
    path("markets/similar", create_help_views.similar, name="similar_markets"),
    path("templates", create_help_views.templates, name="templates"),
    path("assist", assist_views.assist, name="assist"),
    path("drafts/<str:code>", draft_views.draft, name="draft"),
    path("feed/reset-hidden", views.reset_dismissals, name="reset_dismissals"),
    path("markets/<int:pk>/dismiss", views.dismiss_market, name="dismiss_market"),
    path("markets/<int:pk>", views.market, name="market"),
    path("markets/<int:pk>/history", views.history, name="history"),
    path("markets/<int:pk>/quote", views.quote, name="quote"),
    path("markets/<int:pk>/buy", views.buy, name="buy"),
    path("markets/<int:pk>/sell", views.sell, name="sell"),
    path("markets/<int:pk>/star", views.star, name="star"),
    path("markets/<int:pk>/notify", views.notify_level, name="notify_level"),
    path("markets/<int:pk>/share", views.share, name="share"),
    path("markets/<int:pk>/report", views.report, name="report"),
    path("markets/<int:pk>/brag", brag_views.brag, name="brag"),
    # «Колесо дня» (wheel_views) has no routes since 10.11.2026: not part of the product for now.
    path("challenges", challenge_views.challenges, name="challenges"),
    path("challenges/<str:code>", challenge_views.challenge, name="challenge"),
    path("challenges/<str:code>/accept", challenge_views.accept, name="challenge_accept"),
    path("challenges/<str:code>/cancel", challenge_views.cancel, name="challenge_cancel"),
    path("challenges/<str:code>/answer", challenge_views.answer, name="challenge_answer"),
    path("challenges/<str:code>/complaint", challenge_views.complaint, name="challenge_complaint"),
    path("challenges/<str:code>/share", challenge_views.share, name="challenge_share"),
    path("chats", chat_views.chat_list, name="chats"),
    path("chats/<str:code>", chat_views.chat, name="chat"),
    path("chats/<str:code>/markets", chat_views.chat_markets, name="chat_markets"),
    path("chats/<str:code>/rating", chat_views.chat_rating, name="chat_rating"),
    path("mine", views.mine, name="mine"),
    path("rating", views.rating, name="rating"),
    path("profile", views.profile, name="profile"),
    path("traders/<int:pk>", views.trader_profile, name="trader_profile"),
    path("notifications", views.notifications, name="notifications"),
    path("notifications/read", views.notifications_read, name="notifications_read"),
    path("profile/history", views.profile_history, name="profile_history"),
    path("events", views.events, name="events"),
]
