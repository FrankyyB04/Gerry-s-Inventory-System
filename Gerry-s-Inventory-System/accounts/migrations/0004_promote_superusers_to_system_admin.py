from django.db import migrations


def promote_superusers_to_system_admin(apps, schema_editor):
    """
    Existing developer/superuser accounts were provisioned before the System Administrator
    role existed. Promote them so the new analytics dashboard and account management apply
    without deleting or recreating any account.
    """
    AccountUser = apps.get_model('accounts', 'AccountUser')
    AccountUser.objects.filter(is_superuser=True).update(role='SYSTEM_ADMIN', is_staff=True)


def demote_system_admins(apps, schema_editor):
    AccountUser = apps.get_model('accounts', 'AccountUser')
    AccountUser.objects.filter(role='SYSTEM_ADMIN', is_superuser=False).update(role='STAFF')


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_alter_accountuser_role_and_more'),
    ]

    operations = [
        migrations.RunPython(promote_superusers_to_system_admin, demote_system_admins),
    ]
