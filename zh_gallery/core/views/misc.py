"""Служебные вьюхи, не привязанные к галерее."""

from __future__ import annotations

from django.conf import settings
from django.http import HttpResponsePermanentRedirect
from django.views.decorators.http import require_safe


@require_safe
def favicon(request) -> HttpResponsePermanentRedirect:
    """Браузеры сами запрашивают /favicon.ico, даже если в head есть rel=icon.

    Отдаём постоянный редирект на статичную иконку. Путь без хеша: файл лежит
    в STATIC_ROOT, nginx отдаёт его с кэшем, а манифест staticfiles на этом
    маршруте не нужен.
    """
    return HttpResponsePermanentRedirect(f"{settings.STATIC_URL}core/images/favicon.png")
