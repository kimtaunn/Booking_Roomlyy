from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UsernameField


class StyledAuthenticationForm(AuthenticationForm):
    username = UsernameField(
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autofocus": True,
                "autocomplete": "username",
                "placeholder": "Tên tài khoản",
            }
        )
    )
    password = forms.CharField(
        label="Mật khẩu",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "autocomplete": "current-password",
                "placeholder": "Mật khẩu",
            }
        ),
    )


class UserRoleForm(forms.Form):
    email = forms.EmailField(
        label="Email tài khoản",
        widget=forms.EmailInput(
            attrs={"class": "form-control", "placeholder": "email@example.com"}
        ),
    )
    role = forms.ChoiceField(
        label="Vai trò",
        choices=get_user_model().Role.choices,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
