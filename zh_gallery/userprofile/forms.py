"""Формы django-allauth в стиле Bulma.

Все кастомные формы приводили один и тот же список полей к классу ``input``;
вместо семи копий — один миксин.
"""

from __future__ import annotations

import logging
import time

from allauth.account import app_settings
from allauth.account.forms import (
    AddEmailForm,
    ChangePasswordForm,
    LoginForm,
    ResetPasswordForm,
    ResetPasswordKeyForm,
    SetPasswordForm,
    SignupForm,
)
from allauth.socialaccount.forms import SignupForm as SocialSignupForm
from django import forms
from django.conf import settings
from django.core import signing
from django.forms import CheckboxInput, Select, Textarea
from django.utils.translation import gettext_lazy as _

from core.http import client_ip

from .fields import CustomCharField
from .models import PersonalDataConsent

logger = logging.getLogger(__name__)

# Соль подписи и срок жизни формы регистрации. Подпись не даёт подделать
# время начала заполнения, а срок не даёт отправить форму, скачанную давно.
SIGNUP_TIMESTAMP_SALT = "userprofile.signup-started-at"
SIGNUP_FORM_MAX_AGE = 60 * 60 * 4


def sign_signup_timestamp() -> str:
    """Подписанное время выдачи формы (скрытое поле)."""
    return signing.dumps(time.time(), salt=SIGNUP_TIMESTAMP_SALT)


def read_signup_timestamp(value: str) -> float | None:
    """Время выдачи формы из подписи; None, если подпись битая или старая."""
    try:
        # max_age проверяет возраст подписи, поэтому срок жизни формы считаем
        # ещё и по самому времени: иначе старую форму можно подписать заново.
        started_at = float(
            signing.loads(value, salt=SIGNUP_TIMESTAMP_SALT, max_age=SIGNUP_FORM_MAX_AGE)
        )
    except (signing.BadSignature, TypeError, ValueError):
        return None
    if started_at > time.time() or time.time() - started_at > SIGNUP_FORM_MAX_AGE:
        return None
    return started_at


def consent_field() -> forms.BooleanField:
    """Обязательное согласие на обработку ПДн (ст. 9 152-ФЗ)."""
    return forms.BooleanField(
        label=_("I agree to the processing of personal data"),
        required=True,
        error_messages={"required": _("Without consent we cannot create an account")},
        widget=forms.CheckboxInput(attrs={"class": "checkbox"}),
    )


def save_consent(user, request) -> None:
    """Записать версию политики, IP и User-Agent на момент согласия."""
    PersonalDataConsent.objects.update_or_create(
        user=user,
        defaults={
            "policy_version": settings.PRIVACY_POLICY_VERSION,
            "ip_address": client_ip(request),
            "user_agent": request.META.get("HTTP_USER_AGENT", "")[:255],
        },
    )


class BulmaFormMixin:
    """Добавляет CSS-класс Bulma ко всем полям формы.

    Класс зависит от типа виджета: чекбокс «запомнить меня» с классом ``input``
    превращался в пустое текстовое поле на всю ширину.
    """

    def widget_class_for(self, widget) -> str:
        if isinstance(widget, CheckboxInput):
            return "checkbox"
        if isinstance(widget, Select):
            return "select"
        if isinstance(widget, Textarea):
            return "textarea"
        return "input"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            classes = field.widget.attrs.get("class", "")
            widget_class = self.widget_class_for(field.widget)
            if widget_class not in classes.split():
                field.widget.attrs["class"] = f"{classes} {widget_class}".strip()


class LoginFormAllAuth(BulmaFormMixin, LoginForm):
    """Логин: у allauth поле называется «Login», подписываем понятнее."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "login" in self.fields:
            self.fields["login"].label = _("Username or e-mail")


class SignupFormAllAuth(BulmaFormMixin, SignupForm):
    """Регистрация: логин латиницей, согласие на ПДн и защита от ботов."""

    username = CustomCharField(
        label=_("Username"),
        min_length=app_settings.USERNAME_MIN_LENGTH,
        widget=forms.TextInput(attrs={"placeholder": _("Username"), "autocomplete": "username"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # allauth собирает self.fields заново из ACCOUNT_SIGNUP_FIELDS,
        # поэтому поля, объявленные в классе, теряются — добавляем после super()
        self.fields["consent"] = consent_field()
        # Ловушка для ботов: поле спрятано стилями, человек его не видит и не заполняет
        self.fields["website"] = forms.CharField(
            label=_("Website"),
            required=False,
            widget=forms.TextInput(
                attrs={
                    "class": "auth-honeypot",
                    "tabindex": "-1",
                    "autocomplete": "off",
                    "aria-hidden": "true",
                }
            ),
        )
        # Подписанное время выдачи формы: слишком быструю отправку считаем ботом
        self.fields["form_started_at"] = forms.CharField(
            required=False,
            widget=forms.HiddenInput,
        )
        if not self.is_bound:
            self.fields["form_started_at"].initial = sign_signup_timestamp()

    def clean(self):
        cleaned_data = super().clean()
        self._reject_bots()
        return cleaned_data

    def _reject_bots(self) -> None:
        if (self.data.get("website") or "").strip():
            logger.warning("signup: заполнено honeypot-поле, форма отклонена")
            raise forms.ValidationError(
                _("The form could not be verified. Please reload the page and try again.")
            )

        started_at = read_signup_timestamp(self.data.get("form_started_at") or "")
        if started_at is None:
            logger.warning("signup: нет или испорчена метка времени формы")
            raise forms.ValidationError(
                _("The form has expired. Please reload the page and try again.")
            )
        if time.time() - started_at < settings.SIGNUP_MIN_SECONDS:
            logger.warning(
                "signup: форма отправлена быстрее, чем за %s с", settings.SIGNUP_MIN_SECONDS
            )
            raise forms.ValidationError(
                _("The form was submitted too quickly. Please reload the page and try again.")
            )

    def save(self, request):
        user = super().save(request)
        save_consent(user, request)
        return user


class SocialSignupFormAllAuth(BulmaFormMixin, SocialSignupForm):
    """Завершение регистрации после входа через провайдера.

    Показывается всегда (SOCIALACCOUNT_AUTO_SIGNUP=False), потому что без формы
    негде взять согласие на обработку ПДн.
    """

    username = CustomCharField(
        label=_("Username"),
        min_length=app_settings.USERNAME_MIN_LENGTH,
        widget=forms.TextInput(attrs={"placeholder": _("Username"), "autocomplete": "username"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["consent"] = consent_field()

    def save(self, request):
        user = super().save(request)
        save_consent(user, request)
        return user


class AddEmailFormAllAuth(BulmaFormMixin, AddEmailForm):
    pass


class ChangePasswordFormAllAuth(BulmaFormMixin, ChangePasswordForm):
    pass


class SetPasswordFormAllAuth(BulmaFormMixin, SetPasswordForm):
    pass


class ResetPasswordFormAllAuth(BulmaFormMixin, ResetPasswordForm):
    pass


class ResetPasswordKeyFormAllAuth(BulmaFormMixin, ResetPasswordKeyForm):
    pass
