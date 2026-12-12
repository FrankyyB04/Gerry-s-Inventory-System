import io

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from PIL import Image

from .models import AccountUser

AVATAR_MAX_UPLOAD_BYTES = 2 * 1024 * 1024
AVATAR_MIN_SIDE = 64
AVATAR_MAX_SIDE = 6000
AVATAR_MAX_PIXELS = 24_000_000
AVATAR_ALLOWED_FORMATS = {'JPEG', 'PNG', 'WEBP'}


class AccountIDLoginForm(forms.Form):
    account_id = forms.CharField(
        max_length=30,
        strip=True,
        widget=forms.TextInput(attrs={
            'id': 'id_account_id',
            'class': 'auth-input',
            'placeholder': 'Enter your account id',
            'autocomplete': 'username',
            'autocapitalize': 'characters',
            'spellcheck': 'false',
            'required': True,
        }),
        label='Account ID',
    )
    password = forms.CharField(
        max_length=128,
        strip=False,
        widget=forms.PasswordInput(attrs={
            'id': 'id_password',
            'class': 'auth-input',
            'placeholder': 'Enter your password',
            'autocomplete': 'current-password',
            'required': True,
        }),
        label='Password',
    )
    remember_me = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={
            'id': 'id_remember_me',
            'class': 'auth-checkbox',
        }),
        label='Remember me on this branch terminal',
    )

    def clean_account_id(self):
        return self.cleaned_data['account_id'].strip().upper()


class AvatarUploadForm(forms.Form):
    """
    Server-side validation for a profile picture upload.
    The browser crop is untrusted: the payload must sniff as a real JPEG/PNG/WebP
    within the size and dimension limits before it is decoded and re-encoded.
    """
    avatar = forms.FileField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.decoded_image = None

    def clean_avatar(self):
        upload = self.cleaned_data['avatar']
        if upload.size is None or upload.size == 0:
            raise ValidationError('The selected file is empty.')
        if upload.size > AVATAR_MAX_UPLOAD_BYTES:
            raise ValidationError('Choose an image no larger than 2 MB.')

        raw = upload.read()

        try:
            image = Image.open(io.BytesIO(raw))
            image_format = (image.format or '').upper()
            width, height = image.size
        except Exception:
            raise ValidationError('That file is not a readable image.')

        if image_format not in AVATAR_ALLOWED_FORMATS:
            image.close()
            raise ValidationError('Profile pictures must be a JPG, PNG or WebP image.')
        if width < AVATAR_MIN_SIDE or height < AVATAR_MIN_SIDE:
            image.close()
            raise ValidationError('That image is too small — use at least 64 × 64 pixels.')
        if width > AVATAR_MAX_SIDE or height > AVATAR_MAX_SIDE or width * height > AVATAR_MAX_PIXELS:
            image.close()
            raise ValidationError('That image is too large — use an image no bigger than 6000 × 6000 pixels.')

        try:
            image.load()
        except Exception:
            image.close()
            raise ValidationError('That image could not be decoded.')

        self.decoded_image = image
        return upload


class BranchAccountForm(forms.ModelForm):
    """
    System Administrator account provisioning form (Business Rule 2).
    The Store Manager and Staff still cannot reach this form; only the
    System Administrator role can create or update branch accounts.
    """
    password = forms.CharField(
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'autocomplete': 'new-password',
            'placeholder': 'Minimum 10 characters',
        }),
        help_text='Required for new accounts. Leave blank when editing to keep the current password.',
    )

    class Meta:
        model = AccountUser
        fields = ['account_id', 'full_name', 'role', 'job_position', 'is_active']
        widgets = {
            'account_id': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. STF-LUC-003',
                'autocapitalize': 'characters',
                'spellcheck': 'false',
            }),
            'full_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Maria Santos',
            }),
            'role': forms.Select(attrs={'class': 'select-input'}),
            'job_position': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Kitchen Staff, Bar Staff, Store Manager',
            }),
        }
        labels = {
            'account_id': 'Account ID',
            'full_name': 'Full name',
            'role': 'System role',
            'job_position': 'Job position (identification only)',
            'is_active': 'Account active',
        }

    def __init__(self, *args, **kwargs):
        self.is_create = kwargs.pop('is_create', False)
        self.actor = kwargs.pop('actor', None)
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = [
            (AccountUser.Role.STAFF, 'Staff'),
            (AccountUser.Role.STORE_MANAGER, 'Store Manager'),
            (AccountUser.Role.SYSTEM_ADMIN, 'System Administrator'),
        ]
        self.fields['password'].required = self.is_create
        if not self.is_create:
            self.fields['account_id'].disabled = True

    def clean_password(self):
        password = self.cleaned_data.get('password', '')
        if password:
            validate_password(password, self.instance)
        return password

    def clean(self):
        cleaned_data = super().clean()
        if not self.is_create and self.actor and self.instance and self.instance.pk == self.actor.pk:
            if not cleaned_data.get('is_active', True):
                self.add_error('is_active', 'You cannot deactivate your own System Administrator account.')
            if cleaned_data.get('role') != AccountUser.Role.SYSTEM_ADMIN:
                self.add_error('role', 'You cannot downgrade your own System Administrator role.')
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get('password', '')
        if password:
            user.set_password(password)
        if commit:
            user.save()
        return user
