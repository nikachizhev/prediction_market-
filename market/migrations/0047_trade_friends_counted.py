from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("market", "0046_trade_friends_shared_at")]
    operations = [
        migrations.AddField(
            model_name="trade", name="friends_counted",
            field=models.BooleanField(default=False),
        ),
    ]
