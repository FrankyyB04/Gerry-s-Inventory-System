from django import forms


class AccountIDLoginForm(forms.Form):
    account_id = forms.CharField(
        max_length=30,
        strip=True,
        widget=forms.TextInput(attrs={
            'id': 'id_account_id',
            'class': 'auth-input',
            'placeholder': 'e.g., MGR-LUC-001 or STF-LUC-001',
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
            'placeholder': 'Enter your assigned password',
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
