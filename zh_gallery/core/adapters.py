"""Адаптер django-allauth.

Проект использует только HTML-письма (шаблоны ``*_message.html`` и
``*_subject.html``), поэтому стандартный адаптер, который ищет ``*.txt``,
падал бы с TemplateDoesNotExist при регистрации. Раньше этот класс лежал в
``core/utils.py`` и нигде не был подключён — то есть письма подтверждения
фактически не работали.

Служебные письма allauth (уведомления о смене пароля, «аккаунт уже есть»,
отключение провайдера) присылают свой набор шаблонов. Если для какого-то из
них HTML-шаблона в проекте нет, письмо уходит обычным текстом — иначе запрос
падал бы с 500 на ровном месте (так ломался сброс пароля для неизвестного
адреса).
"""

from __future__ import annotations

import logging

from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template import TemplateDoesNotExist
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


class AccountAdapter(DefaultAccountAdapter):
    """Отправляет письма в HTML, умеет закрывать регистрацию и не падать без шаблона."""

    def is_open_for_signup(self, request):
        """SIGNUP_ENABLED=False закрывает и форму, и прямой заход на /accounts/signup/."""
        return bool(settings.SIGNUP_ENABLED) and super().is_open_for_signup(request)

    def _render_subject(self, template_prefix, context) -> str:
        try:
            subject = render_to_string(f"{template_prefix}_subject.html", context)
        except TemplateDoesNotExist:
            subject = render_to_string(f"{template_prefix}_subject.txt", context)
        subject = " ".join(subject.splitlines()).strip()
        return self.format_email_subject(subject)

    def render_mail(self, template_prefix, email, context, headers=None, **kwargs):
        recipients = [email] if isinstance(email, str) else email
        subject = self._render_subject(template_prefix, context)

        try:
            body = render_to_string(
                f"{template_prefix}_message.html", context, request=self.request
            ).strip()
        except TemplateDoesNotExist:
            logger.warning(
                "письмо %s: нет HTML-шаблона, отправляю текстовую версию", template_prefix
            )
            body = render_to_string(f"{template_prefix}_message.txt", context, request=self.request)
            return EmailMultiAlternatives(
                subject,
                body,
                self.get_from_email(),
                recipients,
                headers=headers or {},
            )

        if not body:
            raise TemplateDoesNotExist(f"{template_prefix}_message.html")

        message = EmailMultiAlternatives(
            subject,
            body,
            self.get_from_email(),
            recipients,
            headers=headers or {},
        )
        # Письмо без текстовой части: почтовые клиенты покажут HTML
        message.attach_alternative(body, "text/html")
        return message
