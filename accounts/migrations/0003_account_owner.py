import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def quarantine_legacy_accounts(apps, schema_editor):
    Account = apps.get_model("accounts", "Account")
    accounts = Account.objects.using(schema_editor.connection.alias).filter(
        owner__isnull=True
    )
    if not accounts.exists():
        return
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    owner = User.objects.using(schema_editor.connection.alias).create(
        # The initial auth migration limits usernames to 30 characters.
        username=f"legacy-{uuid.uuid4().hex[:23]}",
        password="!",
        is_active=False,
    )
    accounts.update(owner_id=owner.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_account_money_balance"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="owner",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="wallet_accounts",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(quarantine_legacy_accounts, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="account",
            name="owner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="wallet_accounts",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
