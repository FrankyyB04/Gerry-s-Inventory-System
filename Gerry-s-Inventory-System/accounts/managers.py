from django.contrib.auth.base_user import BaseUserManager


class AccountUserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, account_id, full_name, role, job_position, password, **extra_fields):
        if not account_id:
            raise ValueError('The Account ID must be provided.')
        account_id = account_id.strip().upper()
        user = self.model(
            account_id=account_id,
            full_name=full_name.strip(),
            role=role,
            job_position=job_position.strip(),
            **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, account_id, full_name, role='STAFF', job_position='Kitchen Staff', password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(account_id, full_name, role, job_position, password, **extra_fields)

    def create_superuser(self, account_id, full_name='System Developer Admin', password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        return self._create_user(
            account_id=account_id,
            full_name=full_name,
            role='STORE_MANAGER',
            job_position='System Administrator',
            password=password,
            **extra_fields,
        )
