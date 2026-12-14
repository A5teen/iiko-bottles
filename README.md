# iikoOffice в Bottles на Linux

Скрипт ставит iikoOffice (бэк-офис iiko) в отдельную бутылку [Bottles](https://usebottles.com)
под Linux и позволяет держать рядом несколько версий.

Проверено на Fedora 45 (Wayland), должно работать на любом дистрибутиве с Flatpak:
CachyOS/Arch, Ubuntu, Debian и т.д.

## Что умеет

```bash
# 1. Поставить всё с нуля: Bottles, эталонная бутылка, .NET 4.8, iikoOffice
./iiko-bottles.py bootstrap --version 9.6 \
    --installer ~/Загрузки/iiko_9.6.7053.0_RMS_BackOffice.exe

# 2. Добавить ещё одну версию (клонирует эталонную бутылку, ~5 минут)
./iiko-bottles.py add --version 9.5 \
    --installer ~/Загрузки/iiko_9.5.9053.0_RMS_BackOffice.exe

# 3. Посмотреть бутылки
./iiko-bottles.py list

# 4. Удалить бутылку и её ярлык (спросит подтверждение)
./iiko-bottles.py remove --version 9.5
```

После этого iikoOffice появляется в меню приложений (`iikoOffice 9.6`, `iikoOffice 9.5`).

Запуск из терминала:

```bash
flatpak run --command=bottles-cli com.usebottles.bottles run -b iiko   -p iikoOffice
flatpak run --command=bottles-cli com.usebottles.bottles run -b iiko95 -p iikoOffice
```

Имя бутылки берётся из версии: `9.6` → `iiko96`, `9.5` → `iiko95`. Эталонная бутылка
всегда называется `iiko`.

Название ярлыка берётся из полной версии в имени установщика:
`iiko_9.5.9053.0_RMS_BackOffice.exe` → `iikoOffice 9.5.9053`. Полную версию можно
передать и явно: `--version 9.5.9053`.

## Требования

- Linux с Flatpak и доступом к Flathub
- `7z`, `python3`, `desktop-file-utils`

```bash
# Fedora
sudo dnf install flatpak 7zip python3 desktop-file-utils

# Arch / CachyOS
sudo pacman -S flatpak 7zip python desktop-file-utils

# Debian / Ubuntu
sudo apt install flatpak p7zip-full python3 desktop-file-utils
```

Bottles скрипт поставит сам (Flatpak, пользовательская установка).

Нужен установщик iikoOffice: `iiko_<версия>_RMS_BackOffice.exe` из партнёрского
портала iiko или от поставщика. В репозиторий он не входит.

## Как это работает

Штатный установщик iikoOffice под Wine не проходит: WiX-бандл спотыкается о
Microsoft POS for .NET, которому нужен `InstallUtil` из .NET Framework.

Поэтому скрипт:

1. вырезает из `.exe` контейнер полезной нагрузки (WiX Burn → CAB);
2. находит среди частей ту, где лежит `BackOffice.exe`;
3. ставит `.NET Framework 4.8` отдельным офлайн-установщиком внутрь бутылки
   (скачивается с сайта Microsoft в `~/.local/share/iiko-wine/installers/`);
4. распаковывает файлы iikoOffice в `C:\Program Files\iiko\BackOffice`;
5. добавляет ярлык.

Для новых версий бутылка не создаётся заново: клонируется эталонная `iiko`,
в которой уже стоит .NET, и подменяются только файлы приложения.

## Ограничения

- **Автообновление iikoOffice не работает**: служебные компоненты установщика
  (Troubleshooter, Registration, апдейтер) не ставятся.
- **CefSharp не инициализируется** (нет VC++ runtime) — встроенные веб-панели
  (iikoCard и подобные) могут быть пустыми. Справочники и обычные формы работают.
- Отчёты, печать и экспорт в Excel не тестировались.
- Это неофициальный способ, к iiko отношения не имеющий.

## Ресурсы

- Диск: ~3,5 ГБ на бутылку, ~8 ГБ на две.
- ОЗУ: ~1–1,5 ГБ на запущенную бутылку.
- Остановка: кнопка **Stop** в Bottles.

## Удалить

```bash
# ярлыки
rm -f ~/.local/share/applications/iiko-office*.desktop

# бутылки (все)
rm -rf ~/.var/app/com.usebottles.bottles/data/bottles/bottles/iiko*

# кэш установщиков
rm -rf ~/.local/share/iiko-wine
```
