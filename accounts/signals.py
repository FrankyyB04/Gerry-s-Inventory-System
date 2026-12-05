from django.db.models.signals import post_migrate, post_save
from django.dispatch import receiver

from .models import AccountUser
from .permissions import sync_role_groups_and_permissions, sync_user_role_permissions


@receiver(post_migrate)
def ensure_rbac_groups_after_migrate(sender, **kwargs):
    if sender.name in ('accounts', 'inventory'):
        sync_role_groups_and_permissions()


@receiver(post_save, sender=AccountUser)
def sync_account_user_group_on_save(sender, instance, **kwargs):
    sync_user_role_permissions(instance)
