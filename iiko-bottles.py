#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
iikoOffice в Bottles под Linux.

Две команды:

  bootstrap  — с нуля: ставит Bottles (Flatpak), создаёт эталонную бутылку,
               кладёт .NET Framework 4.8 и распаковывает iikoOffice.

  add        — ещё одна версия: клонирует эталонную бутылку (там уже .NET),
               распаковывает в неё файлы новой версии и создаёт ярлык.

Пример:
  ./iiko-bottles.py bootstrap     # установщик берётся из Загрузок/Downloads
  ./iiko-bottles.py add           # добавить версию из свежего установщика
  ./iiko-bottles.py list

Установщики iikoOffice в репозиторий не входят: их нужно скачать самому
(партнёрский портал iiko / поставщик).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

# --------------------------------------------------------------------------

BOTTLE_PREFIX = "iiko-"
BOTTLES_APP = "com.usebottles.bottles"
BOTTLES_DATA = os.path.expanduser(
    "~/.var/app/com.usebottles.bottles/data/bottles")
BOTTLE_DIR = os.path.join(BOTTLES_DATA, "bottles")
RUNNERS_DIR = os.path.join(BOTTLES_DATA, "runners")
APP_REL = os.path.join("drive_c", "Program Files", "iiko", "BackOffice")
LAUNCHERS = os.path.expanduser("~/.local/share/applications")
CACHE_DIR = os.path.expanduser("~/.local/share/iiko-wine/installers")

NDP48_URL = "https://go.microsoft.com/fwlink/?linkid=2088631"
NDP48_FILE = "ndp48-x86-x64-allos.exe"

MIN_PART = 50 * 1024 * 1024   # мелкие части установщика не проверяем
DOTNET_MARKER = os.path.join(
    "windows", "Microsoft.NET", "Framework64", "v4.0.30319", "mscorlib.dll")


# --------------------------------------------------------------------------
# утилиты

def die(msg: str) -> None:
    print(f"\n[ОШИБКА] {msg}")
    sys.exit(1)


def step(msg: str) -> None:
    print(f"\n==> {msg}")


def ok(msg: str) -> None:
    print(f"    {msg}")


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def need_tools() -> None:
    missing = [t for t in ("flatpak", "7z", "python3") if not shutil.which(t)]
    if missing:
        die("Не хватает программ: " + ", ".join(missing) + "\n"
            "  Fedora:  sudo dnf install flatpak 7zip python3 desktop-file-utils\n"
            "  Arch:    sudo pacman -S flatpak 7zip python desktop-file-utils\n"
            "  Debian:  sudo apt install flatpak p7zip-full python3 desktop-file-utils")
    if not shutil.which("update-desktop-database"):
        print("    предупреждение: нет update-desktop-database "
              "(пакет desktop-file-utils) — ярлык создастся, но меню может "
              "увидеть его не сразу")


def bottle_for(version: str, installer: str) -> str:
    """Имя бутылки = iiko-<полная версия>: iiko-9.5.9053."""
    return BOTTLE_PREFIX + full_version(version, installer)


def iiko_bottles() -> list[str]:
    return [b for b in list_bottles() if b.startswith(BOTTLE_PREFIX)]


def version_of(bottle: str) -> str:
    return bottle[len(BOTTLE_PREFIX):] if bottle.startswith(BOTTLE_PREFIX) else bottle


def source_bottle() -> str:
    """Любая существующая бутылка с .NET — из неё клонируем новую версию."""
    for b in iiko_bottles():
        if dotnet_installed(b):
            return b
    die("Нет готовой бутылки iiko с .NET. Сначала: "
        "iiko-bottles.py bootstrap --version <версия> --installer <файл>")


def find_bottle_by_version(version: str) -> str:
    matches = [b for b in iiko_bottles() if version_of(b).startswith(version)]
    if not matches:
        die(f"Бутылки с версией {version!r} нет. Список: iiko-bottles.py list")
    if len(matches) > 1:
        die("Подходит несколько бутылок: " + ", ".join(matches) +
            ". Укажите точнее через --bottle.")
    return matches[0]


def installer_version(path: str) -> str | None:
    """9.5.9053.0 из имени файла iiko_9.5.9053.0_RMS_BackOffice.exe."""
    m = re.search(r"(\d+\.\d+\.\d+(?:\.\d+)?)", os.path.basename(path))
    return m.group(1) if m else None


def full_version(version: str, installer: str) -> str:
    """Версия для названия ярлыка: 9.5.9053 вместо просто 9.5."""
    if version.count(".") >= 2:
        v = version
    else:
        v = installer_version(installer) or version
    parts = v.split(".")
    while len(parts) > 2 and parts[-1] == "0":
        parts.pop()
    return ".".join(parts)


def download_dirs() -> list[str]:
    """Папка загрузок независимо от локали: ~/Загрузки, ~/Downloads и XDG."""
    dirs = []
    if shutil.which("xdg-user-dir"):
        out = run(["xdg-user-dir", "DOWNLOAD"]).stdout.strip()
        if out and os.path.isdir(out):
            dirs.append(out)
    for name in ("Загрузки", "Downloads"):
        p = os.path.expanduser(f"~/{name}")
        if os.path.isdir(p) and p not in dirs:
            dirs.append(p)
    return dirs


def scan_installers() -> list[str]:
    """Установщики iikoOffice из загрузок, самый свежий первым."""
    found = []
    for d in download_dirs():
        for name in os.listdir(d):
            if re.match(r"iiko_.*BackOffice.*\.exe$", name, re.I):
                p = os.path.join(d, name)
                found.append((os.path.getmtime(p), p))
    found.sort(reverse=True)
    return [p for _, p in found]


def find_installer(explicit: str | None) -> str:
    """Путь к установщику: из --installer либо самый свежий в Загрузках."""
    if explicit:
        p = os.path.expanduser(explicit)
        if os.path.isfile(p):
            return p
        for d in download_dirs():
            cand = os.path.join(d, os.path.basename(p))
            if os.path.isfile(cand):
                return cand
        die(f"Установщик не найден: {explicit}")

    found = scan_installers()
    if not found:
        die("Не нашёл установщик iikoOffice в Загрузках/Downloads.\n"
            "Положите iiko_<версия>_RMS_BackOffice.exe туда или укажите "
            "--installer <путь>.")
    chosen = found[0]
    if len(found) > 1:
        ok(f"в загрузках несколько установщиков, беру самый свежий: "
           f"{os.path.basename(chosen)}")
    return chosen


def resolve_version(version: str | None, installer: str) -> str:
    """Версия из --version либо из имени установщика."""
    if version:
        return version
    v = installer_version(installer)
    if not v:
        die("Не удалось определить версию из имени файла. Укажите --version.")
    return v


def prefix_of(bottle: str) -> str:
    return os.path.join(BOTTLE_DIR, bottle)


# --------------------------------------------------------------------------
# Flatpak / Bottles

def ensure_bottles() -> None:
    step("Проверяю Bottles")
    apps = run(["flatpak", "list", "--app"]).stdout
    if BOTTLES_APP not in apps:
        print("    Bottles не установлен — ставлю из Flathub (10–15 минут)...")
        run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
             "https://dl.flathub.org/repo/flathub.flatpakrepo"], check=False)
        r = run(["flatpak", "install", "--user", "-y", "--noninteractive",
                 "flathub", BOTTLES_APP])
        if r.returncode != 0:
            die("Не удалось поставить Bottles:\n" + (r.stderr or r.stdout).strip())
    # Bottles должен видеть домашнюю папку (установщики, файлы приложения)
    run(["flatpak", "override", "--user", "--filesystem=home", BOTTLES_APP])
    ok("Bottles на месте")


def bottles_cli(*args) -> subprocess.CompletedProcess:
    return run(["flatpak", "run", "--command=bottles-cli", BOTTLES_APP, *args])


def list_bottles() -> list[str]:
    out = bottles_cli("list", "bottles").stdout
    return re.findall(r"^-\s+(\S+)\s*$", out, re.M)


def create_bottle(name: str) -> None:
    step(f"Создаю бутылку {name!r} (несколько минут, первый раз дольше)")
    r = bottles_cli("new", "--bottle-name", name,
                    "--environment", "application", "--arch", "win64")
    if r.returncode != 0 or name not in list_bottles():
        die("Не удалось создать бутылку:\n" + (r.stderr or r.stdout).strip())
    ok("бутылка создана")


def runner_bin() -> str:
    if not os.path.isdir(RUNNERS_DIR):
        die("Нет раннеров Wine — бутылка ещё не создавалась?")
    for d in sorted(os.listdir(RUNNERS_DIR), reverse=True):
        b = os.path.join(RUNNERS_DIR, d, "bin")
        if os.path.exists(os.path.join(b, "wine")):
            return b
    die("Не нашёл бинарник wine в раннерах Bottles")


def wine_shell(bottle: str, script: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    """Выполнить shell-скрипт внутри Wine-окружения бутылки (через flatpak)."""
    prefix = prefix_of(bottle)
    prelude = (
        f"export WINEPREFIX={shell_quote(prefix)}\n"
        f"export PATH={shell_quote(runner_bin())}:$PATH\n"
        f"export WINEDEBUG=-all\n"
        f'cd "$WINEPREFIX/drive_c"\n'
    )
    cmd = ["flatpak", "run", "--command=sh", BOTTLES_APP, "-c", prelude + script]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def shell_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


# --------------------------------------------------------------------------
# .NET Framework 4.8

def dotnet_installed(bottle: str) -> bool:
    return os.path.exists(os.path.join(prefix_of(bottle), "drive_c", DOTNET_MARKER))


def ensure_ndp48() -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, NDP48_FILE)
    if os.path.isfile(path) and os.path.getsize(path) > 100_000_000:
        ok(f".NET 4.8 уже в кэше: {path}")
        return path
    print(f"    качаю .NET 4.8 (~116 МБ) в {path}")
    tmp = path + ".part"
    with urllib.request.urlopen(NDP48_URL, timeout=120) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, 1024 * 1024)
    shutil.move(tmp, path)
    ok("скачано")
    return path


def install_dotnet(bottle: str) -> None:
    step("Ставлю .NET Framework 4.8")
    if dotnet_installed(bottle):
        ok("уже установлен")
        return

    exe = ensure_ndp48()
    dst = os.path.join(prefix_of(bottle), "drive_c", "ndp48.exe")
    shutil.copy2(exe, dst)

    for attempt in (1, 2):
        print(f"    тихая установка, попытка {attempt} (5–10 минут)...")
        try:
            wine_shell(bottle, 'wine C:\\ndp48.exe /q /norestart\nwineserver -w\n',
                       timeout=1800)
        except subprocess.TimeoutExpired:
            pass
        if dotnet_installed(bottle):
            ok(".NET 4.8 установлен")
            return

    # Тихая установка не сработала — запускаем с окном.
    print("\n    Тихий режим не сработал. Сейчас откроется окно установщика .NET 4.8.")  # noqa: E501
    print("    Нажмите «Установить» и дождитесь окончания (5–10 минут), окно закроется само.")
    try:
        wine_shell(bottle, 'wine C:\\ndp48.exe\nwineserver -w\n', timeout=3600)
    except subprocess.TimeoutExpired:
        pass
    if not dotnet_installed(bottle):
        die(".NET 4.8 не установился. Попробуйте вручную: "
            f"flatpak run --command=bottles-cli {BOTTLES_APP} run -b {bottle} -e 'C:\\ndp48.exe'")
    ok(".NET 4.8 установлен")


# --------------------------------------------------------------------------
# разбор установщика iikoOffice

def find_cab_offsets(path: str) -> list[int]:
    offsets, chunk, tail, pos = [], 8 * 1024 * 1024, b"", 0
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            buf = tail + data
            base = pos - len(tail)
            start = 0
            while True:
                i = buf.find(b"MSCF", start)
                if i < 0:
                    break
                offsets.append(base + i)
                start = i + 1
            tail = buf[-3:]
            pos += len(data)
    return offsets


def list_members(cab: str) -> list[tuple[int, str]]:
    out = run(["7z", "l", "-slt", cab]).stdout
    items, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line.strip():
            p = cur.get("Path")
            if p and cur.get("Folder", "-") != "+":
                try:
                    size = int(cur.get("Size", "0") or 0)
                except ValueError:
                    size = 0
                items.append((size, p))
            cur = {}
            continue
        if " = " in line:
            k, v = line.split(" = ", 1)
            cur[k.strip()] = v.strip()
    return items


def carve(src: str, offset: int, dest: str) -> None:
    with open(src, "rb") as s, open(dest, "wb") as d:
        s.seek(offset)
        shutil.copyfileobj(s, d, 1024 * 1024)


def find_payload(installer: str, workdir: str) -> str:
    step("Ищу контейнер с полезной нагрузкой установщика")
    offsets = find_cab_offsets(installer)
    if not offsets:
        die("В установщике не найдено CAB-контейнеров.")
    ok(f"контейнеров: {len(offsets)}")
    for off in offsets[1:]:
        probe = os.path.join(workdir, "probe.cab")
        carve(installer, off, probe)
        names = {n for _, n in list_members(probe)}
        if "a0" in names and len(names) >= 5:
            ok(f"подходит контейнер по смещению {off} ({len(names)} частей)")
            payload = os.path.join(workdir, "payload.cab")
            os.replace(probe, payload)
            return payload
    die("Не нашёл контейнер с частями a0..aN. Возможно, установщик устроен иначе.")


def find_app_part(payload: str, workdir: str) -> str:
    step("Ищу часть с файлами iikoOffice (BackOffice.exe)")
    parts = [(s, n) for s, n in list_members(payload) if s >= MIN_PART]
    if not parts:
        die("В контейнере нет крупных частей — структура установщика изменилась.")
    parts.sort(reverse=True)
    for size, name in parts:
        print(f"    проверяю {name} ({size // (1024 * 1024)} МБ)...")
        part = os.path.join(workdir, name)
        run(["7z", "e", "-y", f"-o{workdir}", payload, name])
        if not os.path.exists(part):
            continue
        probe = os.path.join(workdir, name + "_probe")
        run(["7z", "x", "-y", f"-o{probe}", part])
        if os.path.exists(os.path.join(probe, "BackOffice.exe")):
            ok(f"подходит: {name}")
            shutil.rmtree(probe, ignore_errors=True)
            return part
        shutil.rmtree(probe, ignore_errors=True)
        os.remove(part)
    die("Ни в одной части не нашёлся BackOffice.exe.")


def extract_app(installer: str, bottle: str) -> None:
    step("Распаковываю файлы приложения")
    work = tempfile.mkdtemp(prefix="iiko-payload-")
    try:
        payload = find_payload(installer, work)
        part = find_app_part(payload, work)

        dest = os.path.join(prefix_of(bottle), APP_REL)
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest, exist_ok=True)
        run(["7z", "x", "-y", f"-o{dest}", part])
        if not os.path.exists(os.path.join(dest, "BackOffice.exe")):
            die("После распаковки нет BackOffice.exe.")
        files = sum(len(fs) for _, _, fs in os.walk(dest))
        ok(f"файлов: {files}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --------------------------------------------------------------------------
# ярлыки и программы

def add_program_entry(bottle: str) -> None:
    step("Добавляю программу в бутылку")
    out = bottles_cli("programs", "-b", bottle).stdout
    if "iikoOffice" in out:
        ok("уже есть")
        return
    r = bottles_cli("add", "-b", bottle, "-n", "iikoOffice",
                    "-p", r"C:\Program Files\iiko\BackOffice\BackOffice.exe")
    if r.returncode != 0:
        die("Не удалось добавить программу:\n" + (r.stderr or r.stdout).strip())
    ok("добавлена")


def launcher_path(bottle: str) -> str:
    return os.path.join(LAUNCHERS, f"iiko-office-{version_of(bottle)}.desktop")


def make_launcher(bottle: str, version: str) -> str:
    step("Создаю ярлык в меню")
    os.makedirs(LAUNCHERS, exist_ok=True)
    path = launcher_path(bottle)
    with open(path, "w", encoding="utf-8") as f:
        f.write(
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name=iikoOffice {version}\n"
            f"Comment=Бэк-офис iiko {version} в Wine (Bottles, бутылка {bottle})\n"
            "Exec=/usr/bin/flatpak run --command=bottles-cli "
            f"{BOTTLES_APP} run -b {bottle} -p iikoOffice\n"
            "Icon=com.usebottles.bottles\n"
            "Terminal=false\n"
            "Categories=Office;\n"
            "StartupNotify=false\n"
        )
    run(["update-desktop-database", LAUNCHERS])
    ok(path)
    return path


def dir_size(path: str) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total


def ensure_space(need_bytes: int, what: str) -> None:
    free = shutil.disk_usage(os.path.expanduser("~")).free
    if free < need_bytes:
        die(f"Мало места на диске: нужно ещё ~{need_bytes // (1024**3)} ГБ "
            f"({what}), свободно {free // (1024**3)} ГБ.")


def bottle_is_running(bottle: str) -> bool:
    ps = run(["ps", "-eo", "args"]).stdout
    needle = f"/bottles/{bottle}/"
    return any(needle in line and "wine" in line.lower() for line in ps.splitlines())


def ensure_not_running(bottle: str) -> None:
    if bottle_is_running(bottle):
        die(f"Бутылка {bottle!r} запущена. Нажмите Stop в Bottles и повторите.")


def cleanup_ndp(bottle: str) -> None:
    p = os.path.join(prefix_of(bottle), "drive_c", "ndp48.exe")
    try:
        os.remove(p)
    except FileNotFoundError:
        pass


# --------------------------------------------------------------------------
# команды

def cmd_bootstrap(args) -> None:
    installer = find_installer(args.installer)
    verify_installer(installer)
    print(f"    установщик: {installer}")
    version = resolve_version(args.version, installer)

    ensure_bottles()
    if iiko_bottles():
        die("Уже есть бутылки: " + ", ".join(iiko_bottles()) +
            ". Для новой версии используйте команду add.")

    ensure_space(4 * 1024 ** 3, "новая бутылка с .NET и файлами iikoOffice")

    target = bottle_for(version, installer)
    label = version_of(target)
    create_bottle(target)
    install_dotnet(target)
    extract_app(installer, target)
    cleanup_ndp(target)
    add_program_entry(target)
    make_launcher(target, label)

    print("\nГотово. Запуск: iikoOffice ↔ ярлык в меню, либо")
    print(f"  flatpak run --command=bottles-cli {BOTTLES_APP} run -b {target} -p iikoOffice")
    print("\nЕщё версии: ./iiko-bottles.py add --version <версия> --installer <файл>")


def cmd_add(args) -> None:
    installer = find_installer(args.installer)
    verify_installer(installer)
    print(f"    установщик: {installer}")
    version = resolve_version(args.version, installer)

    ensure_bottles()
    source = source_bottle()
    target = bottle_for(version, installer)
    if os.path.exists(prefix_of(target)):
        die(f"Бутылка {target!r} уже существует. Удалите её: "
            f"iiko-bottles.py remove --bottle {target}")

    ensure_not_running(source)
    ensure_space(dir_size(prefix_of(source)) + 512 * 1024 ** 2, "копия бутылки")

    step(f"Клонирую {source!r} -> {target!r}")
    shutil.copytree(prefix_of(source), prefix_of(target), symlinks=True)
    cfg = os.path.join(prefix_of(target), "bottle.yml")
    with open(cfg, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"^Name: .*$", f"Name: {target}", text, flags=re.M)
    text = re.sub(r"^Path: .*$", f"Path: {target}", text, flags=re.M)
    # в bottle.yml у программ хранится абсолютный путь к папке бутылки
    text = text.replace(prefix_of(source), prefix_of(target))
    with open(cfg, "w", encoding="utf-8") as f:
        f.write(text)
    ok(f"готово: {prefix_of(target)}")
    cleanup_ndp(target)

    extract_app(installer, target)
    make_launcher(target, version_of(target))

    print("\nГотово. Запуск:")
    print(f"  flatpak run --command=bottles-cli {BOTTLES_APP} run -b {target} -p iikoOffice")


def cmd_list(args) -> None:
    bottles = list_bottles()
    if not bottles:
        print("Бутылок нет.")
        return
    for b in bottles:
        suffix = f"  (iiko {version_of(b)})" if b.startswith(BOTTLE_PREFIX) else ""
        print(f"- {b}{suffix}")


def cmd_remove(args) -> None:
    if args.bottle:
        target = args.bottle
        if target not in list_bottles():
            die(f"Бутылки {target!r} нет. Список: iiko-bottles.py list")
    else:
        target = find_bottle_by_version(args.version)
    ensure_not_running(target)

    if not args.yes:
        rest = [b for b in iiko_bottles() if b != target]
        if not rest:
            print("\n    Внимание: это последняя бутылка. После удаления add "
                  "работать не будет, пока не сделаете bootstrap заново.")
        ans = input(f"Удалить бутылку {target!r} ({prefix_of(target)}) и её ярлык? [y/N] ")
        if ans.strip().lower() not in ("y", "yes", "д", "да"):
            print("Отменено.")
            return

    shutil.rmtree(prefix_of(target))
    ok(f"бутылка удалена: {prefix_of(target)}")

    desktop = launcher_path(target)
    if os.path.exists(desktop):
        os.remove(desktop)
        run(["update-desktop-database", LAUNCHERS])
        ok(f"ярлык удалён: {desktop}")
    elif target.startswith(BOTTLE_PREFIX):
        # старый ярлык по короткому имени, если остался от прошлых версий
        old = os.path.join(LAUNCHERS, f"iiko-office-{version_of(target)[:3].replace('.', '')}.desktop")
        if os.path.exists(old):
            os.remove(old)
            run(["update-desktop-database", LAUNCHERS])
            ok(f"старый ярлык удалён: {old}")


def pick_installer(installers: list[str]) -> str | None:
    print("\nУстановщики в загрузках:")
    for i, p in enumerate(installers, 1):
        v = installer_version(p) or "?"
        print(f"  {i}) {os.path.basename(p)}   [версия {v}]")
    ans = input(f"Какой использовать? [1] (Enter — 1): ").strip() or "1"
    if not ans.isdigit() or not 1 <= int(ans) <= len(installers):
        print("    нет такого номера")
        return None
    return installers[int(ans) - 1]


def cmd_menu(args) -> None:
    print("\niikoOffice в Bottles — меню")
    while True:
        bottles = iiko_bottles()
        installers = scan_installers()
        print("\nБутылки:", ", ".join(bottles) if bottles else "нет")
        print("Установщики в загрузках:", len(installers) or "нет")
        print("\n  1) Установить с нуля")
        print("  2) Добавить версию (клонировать готовую бутылку)")
        print("  3) Удалить бутылку")
        print("  0) Выход")
        ans = input("Выбор: ").strip()

        if ans == "0" or ans.lower() in ("q", "exit", "выход"):
            return
        if ans == "3":
            if not bottles:
                print("    бутылок нет")
                continue
            for i, b in enumerate(bottles, 1):
                print(f"  {i}) {b}")
            sel = input(f"Какую удалить? [1]: ").strip() or "1"
            if sel.isdigit() and 1 <= int(sel) <= len(bottles):
                try:
                    cmd_remove(argparse.Namespace(
                        bottle=bottles[int(sel) - 1], version=None, yes=False))
                except SystemExit:
                    pass
            continue

        if ans not in ("1", "2"):
            print("    непонятный выбор")
            continue

        if ans == "1" and bottles:
            print("    Бутылки уже есть: " + ", ".join(bottles) +
                  ".\n    Установка с нуля невозможна — используйте пункт 2 "
                  "(или сначала удалите бутылку пунктом 3).")
            continue

        if not installers:
            print("    В загрузках нет установщиков iikoOffice.\n"
                  "    Положите iiko_<версия>_RMS_BackOffice.exe в Загрузки/Downloads.")
            continue

        chosen = pick_installer(installers)
        if not chosen:
            continue

        try:
            if ans == "1":
                cmd_bootstrap(argparse.Namespace(installer=chosen, version=None))
            else:
                cmd_add(argparse.Namespace(installer=chosen, version=None))
        except SystemExit:
            pass
        input("\nНажмите Enter, чтобы вернуться в меню...")


def verify_installer(path: str) -> None:
    size = os.path.getsize(path)
    if size < 100 * 1024 * 1024:
        die(f"Файл подозрительно мал ({size // (1024*1024)} МБ): {path}\n"
            "Похоже, это не полный установщик iikoOffice.")
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic != b"MZ":
        die(f"Это не Windows-исполняемый файл (нет сигнатуры MZ): {path}")
    if not path.lower().endswith(".exe"):
        print(f"    предупреждение: файл не .exe — {path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="iikoOffice в Bottles на Linux",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("menu", help="интерактивное меню (по умолчанию)")
    p.set_defaults(func=cmd_menu)

    p = sub.add_parser("bootstrap", help="поставить всё с нуля")
    p.add_argument("--version", help="номер версии (по умолчанию — из имени установщика)")
    p.add_argument("--installer", help="путь к установщику (по умолчанию — свежий в Загрузках)")
    p.set_defaults(func=cmd_bootstrap)

    p = sub.add_parser("add", help="добавить ещё одну версию iikoOffice")
    p.add_argument("--version", help="номер версии (по умолчанию — из имени установщика)")
    p.add_argument("--installer", help="путь к установщику (по умолчанию — свежий в Загрузках)")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="показать бутылки")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("remove", help="удалить бутылку и её ярлык")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--version", help="версия, например 9.5")
    g.add_argument("--bottle", help="имя бутылки, например iiko95")
    p.add_argument("--yes", "-y", action="store_true", help="без подтверждения")
    p.set_defaults(func=cmd_remove)

    args = parser.parse_args()
    need_tools()
    if not args.cmd:
        cmd_menu(args)
    else:
        args.func(args)


if __name__ == "__main__":
    main()
