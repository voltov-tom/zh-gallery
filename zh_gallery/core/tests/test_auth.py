"""Тесты аутентификации: адаптер писем и формы allauth."""

from __future__ import annotations

import pathlib
import time
from types import SimpleNamespace

import pytest
from allauth.account.adapter import get_adapter
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.core import signing
from django.test import RequestFactory
from django.urls import reverse

from core.adapters import AccountAdapter
from userprofile.forms import (
    SIGNUP_TIMESTAMP_SALT,
    LoginFormAllAuth,
    SignupFormAllAuth,
    SocialSignupFormAllAuth,
    save_consent,
    sign_signup_timestamp,
)


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Лимит регистраций allauth хранит в кэше — между тестами его надо сбрасывать."""
    from django.core.cache import cache

    cache.clear()


def signup_payload(client, **overrides):
    """Поля формы регистрации вместе с подписанной меткой времени.

    Живой пользователь получает поле ``form_started_at`` вместе с формой;
    в тестах без него сработала бы защита «форма отправлена слишком быстро».
    """
    response = client.get(reverse("account_signup"))
    payload = {
        "email": "new@example.com",
        "username": "newuser",
        "password1": "strong-password-777",
        "password2": "strong-password-777",
        "consent": "on",
        "form_started_at": response.context["form"]["form_started_at"].value(),
    }
    payload.update(overrides)
    return payload


def test_custom_adapter_is_configured():
    assert settings.ACCOUNT_ADAPTER == "core.adapters.AccountAdapter"
    assert isinstance(get_adapter(), AccountAdapter)


def test_custom_forms_are_wired():
    assert settings.ACCOUNT_FORMS["login"] == "userprofile.forms.LoginFormAllAuth"
    assert settings.ACCOUNT_FORMS["signup"] == "userprofile.forms.SignupFormAllAuth"


@pytest.mark.django_db
def test_signup_sends_html_confirmation_email(client, mailoutbox, settings):
    settings.SIGNUP_MIN_SECONDS = 0

    response = client.post(reverse("account_signup"), signup_payload(client))

    assert response.status_code == 302
    assert len(mailoutbox) == 1
    message = mailoutbox[0]
    assert message.alternatives, "письмо должно содержать HTML-часть"
    html, mimetype = message.alternatives[0]
    assert mimetype == "text/html"
    assert "http" in html


@pytest.mark.django_db
def test_signup_form_rejects_cyrillic_username(settings):
    settings.SIGNUP_MIN_SECONDS = 0
    form = SignupFormAllAuth(
        data={
            "email": "user@example.com",
            "username": "кириллица",
            "password1": "strong-password-777",
            "password2": "strong-password-777",
            "consent": "on",
            "form_started_at": sign_signup_timestamp(),
        }
    )

    assert not form.is_valid()
    assert "username" in form.errors


def test_login_form_has_bulma_classes():
    form = LoginFormAllAuth()

    assert "input" in form.fields["login"].widget.attrs["class"]
    assert "input" in form.fields["password"].widget.attrs["class"]


@pytest.mark.django_db
def test_login_page_has_auth_theme(client):
    response = client.get(reverse("account_login"))

    assert response.status_code == 200
    assert b'class="auth-page"' in response.content
    assert b"core/css/auth.css" in response.content


@pytest.mark.django_db
def test_profile_page_is_not_styled_as_auth_page(client, user):
    response = client.get(reverse("account_view", args=[user.username]))

    assert b'class="auth-page"' not in response.content


@pytest.mark.django_db
def test_remember_me_renders_as_checkbox(client):
    """Раньше чекбоксу доставался класс `input`, и он выглядел как пустое поле."""
    response = client.get(reverse("account_login"))
    form = response.context["form"]

    assert form.fields["remember"].widget.attrs["class"].split() == ["checkbox"]
    assert b'type="checkbox"' in response.content


@pytest.fixture
def social_apps(db):
    """Кнопки провайдеров рисуются, когда SocialApp настроен (как в живой БД)."""
    from allauth.socialaccount.models import SocialApp
    from django.contrib.sites.models import Site

    site = Site.objects.get(pk=settings.SITE_ID)
    app = SocialApp.objects.create(
        provider="yandex", name="Yandex", client_id="yandex-id", secret="test-secret"
    )
    app.sites.add(site)
    return [app]


@pytest.mark.django_db
def test_login_page_uses_official_yandex_button(client, social_apps):
    response = client.get(reverse("account_login"))
    content = response.content

    assert b"socialaccount_provider yandex" in content
    # официальная кнопка «Войти с Яндекс ID» из документации, локальный SVG
    assert b"core/images/social/yandex-login-ru.svg" in content
    assert b"auth-provider--yandex" in content
    assert b"upload.wikimedia.org" not in content
    # кроме Яндекса провайдеров нет
    assert b"socialaccount_provider google" not in content
    assert b"socialaccount_provider vk" not in content
    assert b"socialaccount_provider mailru" not in content


@pytest.mark.django_db
def test_english_login_page_uses_english_yandex_button(client, social_apps):
    client.cookies["django_language"] = "en"

    content = client.get(reverse("account_login")).content

    assert b"core/images/social/yandex-login-en.svg" in content


def test_provider_button_has_russian_translation():
    """В тестах .mo не собирается (он в .gitignore) — проверяем сам каталог."""
    po = pathlib.Path(settings.BASE_DIR) / "locale/ru/LC_MESSAGES/django.po"

    content = po.read_text()
    assert 'msgid "Sign in with Yandex ID"' in content
    assert 'msgstr "Войти с Яндекс ID"' in content


def test_only_russian_providers_are_installed():
    assert "allauth.socialaccount.providers.google" not in settings.INSTALLED_APPS
    assert "allauth.socialaccount.providers.mailru" not in settings.INSTALLED_APPS
    assert "allauth.socialaccount.providers.vk" not in settings.INSTALLED_APPS
    assert "allauth.socialaccount.providers.yandex" in settings.INSTALLED_APPS
    assert list(settings.SOCIALACCOUNT_PROVIDERS) == ["yandex"]


@pytest.mark.django_db
def test_signup_requires_personal_data_consent(client, settings):
    """Без согласия на обработку ПДн (ст. 9 152-ФЗ) аккаунт не создаётся."""
    settings.SIGNUP_MIN_SECONDS = 0

    payload = signup_payload(client, email="no-consent@example.com", username="noconsent")
    payload.pop("consent")

    response = client.post(reverse("account_signup"), payload)

    assert response.status_code == 200
    assert get_user_model().objects.filter(username="noconsent").exists() is False
    assert b"consent" in response.content


@pytest.mark.django_db
def test_signup_stores_consent_record(client, settings):
    settings.PRIVACY_POLICY_VERSION = "2026-11-02"
    settings.SIGNUP_MIN_SECONDS = 0

    client.post(
        reverse("account_signup"),
        signup_payload(client, email="consented@example.com", username="consented"),
    )

    from userprofile.models import PersonalDataConsent

    consent = PersonalDataConsent.objects.get(user__username="consented")
    assert consent.policy_version == "2026-11-02"
    assert consent.ip_address == "127.0.0.1"
    assert consent.granted_at is not None


@pytest.mark.django_db
def test_signup_page_mentions_privacy_policy(client):
    response = client.get(reverse("account_signup"))
    content = response.content

    assert b"auth-checkbox--consent" in content
    assert b"privacy-policy" in content


@pytest.mark.django_db
def test_consent_is_shown_in_account(client, user):
    from userprofile.models import PersonalDataConsent

    PersonalDataConsent.objects.create(user=user, policy_version="2026-11-02")
    client.force_login(user)

    response = client.get(reverse("my_account_view"))

    assert b"profile-consent" in response.content


@pytest.mark.django_db
def test_cookie_notice_is_on_pages(client):
    content = client.get(reverse("frontpage_view")).content

    assert b"data-cookie-notice" in content
    assert b"core/js/cookie.js" in content
    assert b"privacy-policy" in content


@pytest.mark.django_db
def test_signup_can_be_closed_by_setting(client, settings):
    """SIGNUP_ENABLED=False: нет кнопки в шапке и прямой заход не открывает форму."""
    settings.SIGNUP_ENABLED = False

    page = client.get(reverse("account_login"))
    assert b"/accounts/signup/" not in page.content
    assert (
        b"Registration is temporarily closed" in page.content
        or "Регистрация временно закрыта".encode() in page.content
    )

    response = client.get(reverse("account_signup"))
    assert response.status_code == 200
    assert (
        b"temporarily closed" in response.content
        or "Регистрация временно закрыта".encode() in response.content
    )
    assert b'name="password1"' not in response.content


@pytest.mark.django_db
def test_signup_is_open_by_default(client):
    page = client.get(reverse("account_login"))

    assert b"/accounts/signup/" in page.content


@pytest.mark.django_db
def test_signup_rejects_honeypot(client, settings):
    """Бот заполняет спрятанное поле — аккаунт не создаётся."""
    settings.SIGNUP_MIN_SECONDS = 0

    response = client.post(
        reverse("account_signup"),
        signup_payload(
            client,
            email="honeypot@example.com",
            username="honeypot",
            website="https://spam.example",
        ),
    )

    assert response.status_code == 200
    assert get_user_model().objects.filter(username="honeypot").exists() is False
    assert b"auth-alert" in response.content


@pytest.mark.django_db
def test_signup_rejects_too_fast_submission(client, settings):
    """Мгновенная отправка формы — тоже признак бота."""
    settings.SIGNUP_MIN_SECONDS = 60

    response = client.post(
        reverse("account_signup"),
        signup_payload(client, email="too-fast@example.com", username="toofast"),
    )

    assert response.status_code == 200
    assert get_user_model().objects.filter(username="toofast").exists() is False


@pytest.mark.django_db
def test_signup_rejects_forged_or_expired_timestamp(client, settings):
    settings.SIGNUP_MIN_SECONDS = 0

    forged = client.post(
        reverse("account_signup"),
        signup_payload(
            client,
            email="forged@example.com",
            username="forged",
            form_started_at="forged-timestamp",
        ),
    )
    expired = client.post(
        reverse("account_signup"),
        signup_payload(
            client,
            email="expired@example.com",
            username="expired",
            form_started_at=signing.dumps(time.time() - 60 * 60 * 5, salt=SIGNUP_TIMESTAMP_SALT),
        ),
    )

    assert forged.status_code == 200
    assert expired.status_code == 200
    assert get_user_model().objects.filter(username="forged").exists() is False
    assert get_user_model().objects.filter(username="expired").exists() is False


def test_social_signup_form_requires_consent():
    """Соцрегистрация идёт через свою форму — согласие нужно и там."""
    assert settings.SOCIALACCOUNT_AUTO_SIGNUP is False
    assert settings.SOCIALACCOUNT_FORMS["signup"] == "userprofile.forms.SocialSignupFormAllAuth"

    form = SocialSignupFormAllAuth(
        sociallogin=SimpleNamespace(user=User(), email_addresses=[]),
    )

    assert "consent" in form.fields
    assert form.fields["consent"].required is True


@pytest.mark.django_db
def test_save_consent_records_policy_and_request_metadata(settings):
    from userprofile.models import PersonalDataConsent

    settings.PRIVACY_POLICY_VERSION = "2026-12-06"
    request = RequestFactory().post("/", HTTP_USER_AGENT="pytest-agent")
    user = User.objects.create_user("consented2", "c2@example.com", "pass-12345")

    save_consent(user, request)

    consent = PersonalDataConsent.objects.get(user=user)
    assert consent.policy_version == "2026-12-06"
    assert consent.user_agent == "pytest-agent"
    assert consent.ip_address == "127.0.0.1"


@pytest.mark.django_db
def test_social_signup_page_shows_provider_and_consent(client):
    from django.template.loader import render_to_string

    form = SocialSignupFormAllAuth(
        sociallogin=SimpleNamespace(user=User(), email_addresses=[]),
    )
    account = SimpleNamespace(get_provider=lambda: SimpleNamespace(id="yandex"))
    request = RequestFactory().get("/accounts/yandex/login/")

    html = render_to_string(
        "socialaccount/signup.html",
        {"form": form, "account": account, "process": "login"},
        request=request,
    )

    assert "auth-checkbox--consent" in html
    assert "Яндекс" in html
    assert "core/css/auth.css" in html


@pytest.mark.django_db
def test_social_login_page_shows_provider_in_russian(client, social_apps):
    response = client.get(reverse("yandex_login"))

    assert response.status_code == 200
    assert "Яндекс".encode() in response.content
    assert b"csrfmiddlewaretoken" in response.content


@pytest.mark.django_db
def test_connections_page_lists_available_providers(client, user, social_apps):
    client.force_login(user)

    response = client.get(reverse("socialaccount_connections"))

    assert response.status_code == 200
    content = response.content
    assert "Яндекс".encode() in content
    assert b"auth-notice" in content


@pytest.mark.django_db
def test_signup_page_has_honeypot_and_timestamp(client):
    content = client.get(reverse("account_signup")).content

    assert b"auth-hp" in content
    assert b"auth-honeypot" in content
    assert b"form_started_at" in content


@pytest.mark.django_db
def test_password_reset_for_unknown_email_sends_branded_letter(client, mailoutbox):
    """Раньше отсутствие unknown_account_*.html давало 500 на сбросе пароля."""
    response = client.post(reverse("account_reset_password"), {"email": "nobody@example.com"})

    assert response.status_code == 302
    assert len(mailoutbox) == 1
    message = mailoutbox[0]
    assert message.alternatives, "письмо должно быть в HTML"
    assert "Восстановление пароля" in message.subject


@pytest.mark.django_db
def test_password_change_sends_notification(client, user, mailoutbox):
    client.force_login(user)

    response = client.post(
        reverse("account_change_password"),
        {
            "oldpassword": "secret-12345",
            "password1": "new-strong-password-777",
            "password2": "new-strong-password-777",
        },
    )

    assert response.status_code == 302
    assert len(mailoutbox) == 1
    assert mailoutbox[0].alternatives
    assert "Пароль изменён" in mailoutbox[0].subject


@pytest.mark.django_db
def test_mail_falls_back_to_plain_text_without_html_template():
    """Если HTML-шаблона письма нет, уходит текстовая версия, а не 500."""
    adapter = get_adapter()
    adapter.request = RequestFactory().get("/")

    message = adapter.render_mail(
        "account/email/login_code", "user@example.com", {"code": "123456"}
    )

    assert message.alternatives == []
    assert "123456" in message.body


@pytest.mark.django_db
def test_signup_form_accepts_hyphen_and_underscore(settings):
    """Логин из Яндекса часто вида voltov-tom — дефис и подчёркивание разрешены."""
    settings.SIGNUP_MIN_SECONDS = 0
    form = SignupFormAllAuth(
        data={
            "email": "hyphen@example.com",
            "username": "tim-volt_2",
            "password1": "strong-password-777",
            "password2": "strong-password-777",
            "consent": "on",
            "form_started_at": sign_signup_timestamp(),
        }
    )

    assert form.is_valid(), form.errors


@pytest.mark.django_db
@pytest.mark.parametrize("username", ["login", "Email", "my-account", "3rdparty"])
def test_signup_rejects_reserved_username(settings, username):
    """Логин вроде `login` перекрыл бы страницу входа — его нельзя занимать."""
    settings.SIGNUP_MIN_SECONDS = 0
    form = SignupFormAllAuth(
        data={
            "email": "reserved@example.com",
            "username": username,
            "password1": "strong-password-777",
            "password2": "strong-password-777",
            "consent": "on",
            "form_started_at": sign_signup_timestamp(),
        }
    )

    assert not form.is_valid()
    assert "username" in form.errors


@pytest.mark.django_db
def test_signup_rate_limit_returns_styled_page(client, settings):
    """При срабатывании лимита показываем свою страницу, а не голый HTML allauth."""
    settings.ACCOUNT_RATE_LIMITS = {"signup": "2/h/ip"}
    from django.core.cache import cache

    cache.clear()
    client.post(reverse("account_signup"), {})
    client.post(reverse("account_signup"), {})
    response = client.post(reverse("account_signup"), {})

    assert response.status_code == 429
    assert "Слишком много запросов".encode() in response.content
    assert b"auth-page" in response.content


@pytest.mark.django_db
def test_signup_page_offers_yandex_signup(client, social_apps):
    """На странице регистрации тоже есть официальная кнопка Яндекса и подсказка."""
    response = client.get(reverse("account_signup"))

    assert response.status_code == 200
    assert b"socialaccount_provider yandex" in response.content
    assert b"core/images/social/yandex-login-ru.svg" in response.content
    assert "Кнопка Яндекса создаст аккаунт".encode() in response.content
