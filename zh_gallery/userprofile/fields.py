"""Кастомные поля форм."""

from __future__ import annotations

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.utils.translation import gettext_lazy as _

# Первый сегмент путей, которые уже заняты allauth и личным кабинетом
# (`/accounts/login/`, `/accounts/email/`, ...). Пользователь с таким логином
# получил бы профиль по адресу, который перехватывает чужой маршрут.
RESERVED_USERNAMES = frozenset(
    {
        "login",
        "logout",
        "inactive",
        "signup",
        "reauthenticate",
        "email",
        "confirm-email",
        "password",
        "3rdparty",
        "social",
        "sessions",
        "2fa",
        "my-account",
    }
)


def validate_not_reserved_username(value: str) -> None:
    if value.casefold() in RESERVED_USERNAMES:
        raise ValidationError(
            _("This username is reserved. Please choose another one."),
            code="reserved_username",
        )


class CustomCharField(forms.CharField):
    """Логин: латиница, цифры, дефис и подчёркивание (кириллица не допускается).

    Дефис и подчёркивание разрешены, потому что логин из Яндекса часто приходит
    вроде ``voltov-tom``; запрещать его на форме соцрегистрации — лишний барьер.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.validators.append(
            RegexValidator(
                regex=r"^[a-zA-Z0-9_-]+$",
                message=_("Username may contain only Latin letters, digits, hyphen and underscore"),
                code="invalid_username",
            )
        )
        self.validators.append(validate_not_reserved_username)
