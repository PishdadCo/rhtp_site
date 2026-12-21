
from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .models import User


class LoginForm(AuthenticationForm):
    username = forms.EmailField(
        label="آدرس ایمیل",
        widget=forms.EmailInput(attrs={
            "class": "form-input",
            "placeholder": "ایمیل خود را وارد کنید",
            "autocomplete": "email",
            "autofocus": True,
        }),
    )

    password = forms.CharField(
        label="رمز عبور",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "class": "form-input",
            "placeholder": "رمز عبور خود را وارد کنید",
            "autocomplete": "current-password",
        }),
    )


class ProfileForm(forms.ModelForm):

    class Meta:
        model = User
        fields = (
            "first_name",
            "last_name",
            "email",
            "mobile_number",
        )

        labels = {
            "first_name": "نام",
            "last_name": "نام خانوادگی",
            "email": "آدرس ایمیل",
            "mobile_number": "شماره موبایل",
        }

        widgets = {
            "first_name": forms.TextInput(attrs={
                "class": "form-input",
                "autocomplete": "given-name",
            }),
            "last_name": forms.TextInput(attrs={
                "class": "form-input",
                "autocomplete": "family-name",
            }),
            "email": forms.EmailInput(attrs={
                "class": "form-input",
                "autocomplete": "email",
                "dir": "ltr",
            }),
            "mobile_number": forms.TextInput(attrs={
                "class": "form-input",
                "autocomplete": "tel",
                "dir": "ltr",
                "placeholder": "09123456789",
            }),
        }

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_mobile_number(self):
        mobile = self.cleaned_data.get("mobile_number")
        return mobile.strip() if mobile else None
