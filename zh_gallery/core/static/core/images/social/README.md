# Кнопки входа Яндекс ID

`yandex-login-ru.svg` и `yandex-login-en.svg` — официальные кнопки «Войти с
Яндекс ID» («Sign in with Yandex ID») из документации Яндекс ID:

- https://yandex.ru/dev/id/doc/ru/codes/buttons-design
- https://yandex.ru/dev/id/doc/en/codes/buttons-design

Взяты варианты высоты M (44 px, ширина 228 px), основная (чёрная) версия,
скругление 12 px, скачаны 29.12.2026. Файлы не изменялись.

По правилам Яндекса у кнопки нельзя менять цвет, толщину обводки, текст,
иконку и отступы; масштабировать можно только пропорционально. Поэтому в CSS
(`core/static/core/css/auth.css`, `.auth-provider--yandex`) убраны только наши
рамка и фон, а сама картинка масштабируется целиком (`max-width: 100%`).
