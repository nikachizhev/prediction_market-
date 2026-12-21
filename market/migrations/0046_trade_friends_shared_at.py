from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("market", "0045_news_interest")]
    operations = [
        migrations.AddField(
            model_name="trade", name="friends_shared_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
