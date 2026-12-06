"""Кастомные поля форм."""

from __future__ import annotations

from django import forms
from django.core.validators import RegexValidator
from django.utils.translation import gettext_lazy as _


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
