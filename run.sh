#!/usr/bin/env bash
# Запуск фермы (Mac / Linux). Всё нужное ставится само и только один раз:
#   • Python 3.10+  — Homebrew на Mac; apt-get/dnf/pacman на Linux;
#   • adb           — официальный архив Google в .deps/ (без sudo и Homebrew);
#   • scrcpy        — необязателен: тот же пакетный менеджер;
#   • зависимости   — в .venv, переустанавливаются, только если поменялся
#                     backend/requirements.txt.
# Уже стоящее (adb в PATH, скачанное в .deps, готовый .venv) повторно не качается.
set -euo pipefail

cd "$(dirname "$0")"

VENV=".venv"
DEPS=".deps"
OS="$(uname -s)"

say() { echo "→ $*"; }
warn() { echo "⚠️  $*" >&2; }

download() {  # download URL FILE — не выполняет скачанный файл
  if command -v curl >/dev/null 2>&1; then curl -fL --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 120 --retry 2 --retry-max-time 180 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then wget --timeout=15 --tries=3 -O "$2" "$1"
  elif [ -n "${PY:-}" ]; then "$PY" -c 'import socket, sys, urllib.request; socket.setdefaulttimeout(15); urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$1" "$2"
  else warn 'Для загрузки нужен curl или wget.'; return 1; fi
}

find_brew() {
  if command -v brew >/dev/null 2>&1; then return 0; fi
  local prefix
  for prefix in /opt/homebrew /usr/local; do
    if [ -x "$prefix/bin/brew" ]; then export PATH="$prefix/bin:$PATH"; return 0; fi
  done
  return 1
}

ensure_brew() {
  if find_brew; then return 0; fi
  local answer installer
  warn 'Homebrew не найден. Установщик с https://brew.sh может запросить пароль macOS и установить Command Line Tools.'
  printf 'Скачать и запустить официальный установщик Homebrew? [y/N] '
  IFS= read -r answer || answer=''
  case "$answer" in y|Y|yes|YES|да|Да) ;; *) warn 'Установка Homebrew отменена.'; return 1;; esac
  installer="$(mktemp "${TMPDIR:-/tmp}/farm-homebrew.XXXXXX")" || return 1
  if ! download 'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh' "$installer"; then
    rm -f "$installer"; warn 'Не удалось скачать Homebrew.'; return 1
  fi
  # Только после явного согласия; файл сохранён отдельно, не curl | shell / eval.
  if ! /bin/bash "$installer"; then
    rm -f "$installer"; warn 'Homebrew не установлен — исправьте ошибку установщика.'; return 1
  fi
  rm -f "$installer"
  find_brew || { warn 'Установщик завершился, но brew не найден.'; return 1; }
}

as_root() {
  if [ "$(id -u)" = 0 ]; then "$@"
  elif command -v sudo >/dev/null 2>&1; then sudo "$@"
  else warn 'Для установки пакетов нужны root или sudo.'; return 1; fi
}

LINUX_UPDATED=0
linux_install() {
  local feature="$1" package
  if command -v apt-get >/dev/null 2>&1; then
    case "$feature" in python) set -- python3 python3-venv;; adb) set -- adb;; scrcpy) set -- scrcpy;; nss) set -- libnss3-tools;; *) return 1;; esac
    if [ "$LINUX_UPDATED" = 0 ]; then as_root apt-get update || return 1; LINUX_UPDATED=1; fi
    as_root apt-get install -y "$@"
  elif command -v dnf >/dev/null 2>&1; then
    case "$feature" in python) package=python3;; adb) package=android-tools;; scrcpy) package=scrcpy;; nss) package=nss-tools;; *) return 1;; esac
    as_root dnf install -y "$package"
  elif command -v pacman >/dev/null 2>&1; then
    case "$feature" in python) package=python;; adb) package=android-tools;; scrcpy) package=scrcpy;; nss) package=nss;; *) return 1;; esac
    as_root pacman -S --needed --noconfirm "$package"
  else warn 'Автоустановка Linux поддерживает apt-get, dnf или pacman. Установите недостающий пакет вручную.'; return 1; fi
}

# ---------------------------------------------------------------- Python 3.10+
py_ok() { command -v "$1" >/dev/null 2>&1 && "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; }
find_python() {
  local cand
  for cand in python3 python3.13 python3.12 python3.11 python3.10; do
    if py_ok "$cand"; then PY="$cand"; return 0; fi
  done
  if [ "$OS" = Darwin ]; then
    for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3; do
      if py_ok "$cand"; then PY="$cand"; return 0; fi
    done
  fi
  return 1
}

# Preview does not create files, contact registries or run installation commands.
PLAN=0
PROMPT=auto
MINIMAL=0
for arg in "$@"; do
  case "$arg" in
    --plan) PLAN=1 ;;
    --interactive) PROMPT=always ;;
    --minimal) MINIMAL=1 ;;
    --yes) PROMPT=never ;;
    --help|-h)
      printf '%s\n' 'Android Farm   ./run.sh [--plan] [--interactive] [--minimal] [--yes]' \
        '  --plan          только показать состав установки' \
        '  --interactive   выбрать комплект вручную' \
        '  --minimal       без установки scrcpy' \
        '  --yes           без меню, системные подтверждения сохраняются'
      exit 0 ;;
    *) warn "Неизвестный параметр $arg. См. ./run.sh --help"; exit 2 ;;
  esac
done

accent='' green='' dim='' normal=''
if [ -t 1 ] && [ -z "${NO_COLOR+x}" ] && [ "${TERM:-}" != dumb ]; then
  accent=$'\033[1;36m'; green=$'\033[32m'; dim=$'\033[2m'; normal=$'\033[0m'
fi
stage() { printf '\n%s[%s/5]  %s%s\n' "$accent" "$1" "$2" "$normal"; }
ready() { printf '  %s✓%s  %-11s  %s\n' "$green" "$normal" "$1" "$2"; }
needed() { printf '  %s↓%s  %-11s  %s\n' "$accent" "$normal" "$1" "$2"; change=1; }
note() { printf '  %s·%s  %-11s  %s\n' "$dim" "$normal" "$1" "$2"; }
packages() {
  printf '\n%sБиблиотеки сервера%s   PyPI / .venv\n' "$accent" "$normal"
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|'#'*) continue;; esac
    printf '     %s\n' "$line"
  done < backend/requirements.txt
  printf '%s\n' '  pip подберёт зависимости и покажет размеры файлов при загрузке.'
}

preview() {
  change=0
  local source folder
  source='пакетный менеджер ОС'
  if [ "$OS" = Darwin ]; then source='Homebrew'; fi
  printf '\n%sANDROID FARM%s    /    %s    ·    Подготовка\n\n' "$accent" "$normal" "$OS"
  if [ "$OS" = Darwin ] && { [ -z "$PY" ] || { [ "$MINIMAL" = 0 ] && ! command -v scrcpy >/dev/null 2>&1; }; } && ! find_brew; then
    note Homebrew 'пакеты macOS · установим с вашего разрешения'
  fi
  if [ -n "$PY" ]; then ready Python 'сервер · версия 3.10+'
  else needed Python "сервер · $source укажет размер пакетов"; fi
  if [ -x "$VENV/bin/python" ] && cmp -s backend/requirements.txt "$VENV/.requirements.installed" 2>/dev/null; then
    ready .venv 'библиотеки установлены'
  else needed .venv 'библиотеки сервера · pip покажет МБ по файлам'; fi
  if command -v adb >/dev/null 2>&1 || [ -x "$DEPS/platform-tools/adb" ]; then
    ready adb 'связь с телефонами'
  elif [ "$OS" = Linux ] && [ "$(uname -m)" != x86_64 ]; then
    needed adb "связь с телефонами · $source"
  elif [ "$OS" = Darwin ]; then needed adb 'телефоны · Google, ZIP ≈16,6 МБ'
  else needed adb 'телефоны · Google, ZIP ≈9,6 МБ'; fi
  if command -v scrcpy >/dev/null 2>&1; then ready scrcpy 'экран в отдельном окне'
  elif [ "$MINIMAL" = 1 ]; then note scrcpy 'пропустим · трансляция в браузере останется'
  else needed scrcpy "отдельное окно · $source, по желанию"; fi
  folder="${FARM_DATA_DIR:-data}/tls"
  if [ "${FARM_HTTPS:-1}" = 0 ]; then note HTTPS 'отключён в настройках'
  elif [ -n "${FARM_TLS_CERT+x}${FARM_TLS_KEY+x}" ] || [ -e "$folder/cert.pem" ] || [ -e "$folder/key.pem" ]; then
    note HTTPS 'проверим сертификат и ключ'
  elif command -v mkcert >/dev/null 2>&1 || [ -f "$DEPS/mkcert/mkcert" ]; then
    note mkcert 'локальный HTTPS · подтвердите доверие при запросе'
  else needed mkcert 'HTTPS · GitHub ≈4,6–5,3 МБ · проверка SHA-256'; fi
  printf '\n  %sИИ позже%s     Настройки ИИ в браузере · сейчас 0 МБ\n' "$green" "$normal"
  if [ "$change" = 1 ]; then
    printf '  %sОбъём зависит от версии и кэша. Размеры появятся во время установки.%s\n' "$dim" "$normal"
  fi
}

choose_setup() {
  local answer
  if [ "$PROMPT" = never ]; then return; fi
  if [ "$PROMPT" = auto ] && { [ "$MINIMAL" = 1 ] || [ "$change" = 0 ] || [ ! -t 0 ] || [ ! -t 1 ]; }; then return; fi
  while :; do
    printf '\n  %sEnter%s  Продолжить    2  Без scrcpy    3  Пакеты    0  Выход\n  › ' "$accent" "$normal"
    if ! IFS= read -r answer; then printf '\n'; exit 0; fi
    case "$answer" in
      ''|1) return ;;
      2) MINIMAL=1; return ;;
      3) packages ;;
      0|q|Q) exit 0 ;;
      *) warn 'Нажмите Enter или выберите 2, 3 или 0.' ;;
    esac
  done
}

PY="${PYTHON:-}"
if [ -n "$PY" ] && ! py_ok "$PY"; then
  warn 'PYTHON должен указывать на работающий Python 3.10+.'; exit 1
fi
if [ -z "$PY" ]; then find_python || true; fi
preview
if [ "$PLAN" = 1 ]; then packages; exit 0; fi
choose_setup

stage 1 "Python"
if [ -z "$PY" ]; then
  say 'Ставлю Python через пакетный менеджер…'
  case "$OS" in
    Darwin) ensure_brew; brew install python; export PATH="$(brew --prefix)/bin:$PATH";;
    Linux) linux_install python;;
    *) warn "Автоустановка Python не поддерживает $OS."; exit 1;;
  esac
  find_python || { warn 'После установки Python 3.10+ не найден. Проверьте версию в репозитории ОС.'; exit 1; }
fi

# ---------------------------------------------------------------- .venv + зависимости
stage 2 "Библиотеки"
new_env=0
if [ ! -x "$VENV/bin/python" ]; then
  new_env=1
  if [ "$OS" = Linux ] && ! "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then
    say 'Ставлю поддержку виртуального окружения Python…'
    linux_install python
  fi
  say "Создаю виртуальное окружение…"
  "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --disable-pip-version-check --upgrade pip
fi
# Зависимости — заново, только если список изменился с прошлой установки.
if [ "$new_env" = 1 ] || ! cmp -s backend/requirements.txt "$VENV/.requirements.installed" 2>/dev/null; then
  say "Ставлю зависимости (видно ход установки, обычно меньше минуты)…"
  "$VENV/bin/python" -m pip install --disable-pip-version-check -r backend/requirements.txt
  cp backend/requirements.txt "$VENV/.requirements.installed"
  "$VENV/bin/python" -c 'from pathlib import Path
size = sum(p.stat().st_size for p in Path(".venv").rglob("*") if not p.is_symlink() and p.is_file())
print(f"  ✓  Серверное окружение · {size/1_000_000:.1f} МБ на диске")' || true
fi

# ---------------------------------------------------------------- adb
stage 3 "Телефоны"
if command -v adb >/dev/null 2>&1; then
  :   # уже стоит (Homebrew, Android Studio в PATH…)
elif [ -x "$DEPS/platform-tools/adb" ]; then
  export PATH="$PWD/$DEPS/platform-tools:$PATH"
elif [ "$OS" = Linux ] && [ "$(uname -m)" != x86_64 ]; then
  # Официальный Google ZIP для Linux содержит x86_64, не ARM.
  say 'Ставлю adb для архитектуры Linux через пакетный менеджер…'
  if ! linux_install adb || ! command -v adb >/dev/null 2>&1; then
    warn 'adb не установлен — телефоны пока недоступны. Проверьте пакет для архитектуры этой ОС.'
  fi
else
  case "$OS" in
    Darwin) PT="darwin" ;;
    *)      PT="linux" ;;
  esac
  say "Скачиваю adb (Android platform-tools) в $DEPS/…"
  mkdir -p "$DEPS"
  # Не скачалось (нет сети, прокси) — ферма всё равно стартует, просто без
  # телефонов; при следующем запуске попробуем снова.
  if download "https://dl.google.com/android/repository/platform-tools-latest-$PT.zip" "$DEPS/pt.zip"; then
    "$PY" -c 'import os,sys; print("  ✓  Platform Tools · %.1f МБ скачано" % (os.path.getsize(sys.argv[1])/1_000_000))' "$DEPS/pt.zip" || true
    if command -v unzip >/dev/null 2>&1; then unzip -q -o "$DEPS/pt.zip" -d "$DEPS"
    else "$PY" -m zipfile -e "$DEPS/pt.zip" "$DEPS"; chmod +x "$DEPS/platform-tools/"*; fi
    export PATH="$PWD/$DEPS/platform-tools:$PATH"
  else
    warn "adb скачать не удалось — телефоны не будут видны. Поставьте вручную: https://developer.android.com/tools/releases/platform-tools"
  fi
  rm -f "$DEPS/pt.zip"
fi

# ---------------------------------------------------------------- scrcpy (необязательно)
if [ "$MINIMAL" = 0 ] && ! command -v scrcpy >/dev/null 2>&1; then
  say 'Ставлю scrcpy (для кнопки «В окне»)…'
  case "$OS" in
    Darwin) if ensure_brew; then brew install scrcpy || warn 'scrcpy не установлен — кнопка «В окне» недоступна.'; fi;;
    Linux) linux_install scrcpy || warn 'scrcpy не установлен — кнопка «В окне» недоступна.';;
    *) warn "Автоустановка scrcpy не поддерживает $OS.";;
  esac
fi

# ---------------------------------------------------------------- запуск
stage 4 "HTTPS"
HOST="${FARM_HOST:-127.0.0.1}"
PORT="${FARM_PORT:-8777}"
# Проверяем TLS до остановки работающего сервера. Ошибка не откатывает нас на HTTP.
if [ "$OS" = Linux ] && ! command -v certutil >/dev/null 2>&1 &&
  PYTHONPATH="$PWD/backend" "$VENV/bin/python" -c '
import os, sys
from farm import tls
# Only a fresh default certificate needs bootstrap; setup_https validates all other states.
cert, key = tls.certificate_paths()
sys.exit(0 if tls.enabled() and not any(k in os.environ for k in ("FARM_TLS_CERT", "FARM_TLS_KEY"))
         and not cert.exists() and not key.exists() else 1)
'; then
  say 'Ставлю инструменты доверия сертификату браузера…'
  linux_install nss || warn 'Инструменты NSS не установлены; настройка HTTPS проверит доступное хранилище доверия.'
fi
"$VENV/bin/python" backend/tools/setup_https.py --bootstrap
URL="$(PYTHONPATH="$PWD/backend" "$VENV/bin/python" -m farm.tls)"

# Старый сервер этой же папки останавливаем сами: иначе новый не займёт порт, а
# если порт свободен — два сервера делили бы телефоны и мешали друг другу.
# Чужие программы не трогаем: убиваем только `farm.server` из нашей папки
# backend, и только тот, что слушает НАШ порт, либо завис и не слушает ничего.
# Вторую ферму на другом порту (её могли запустить нарочно) не трогаем.
# Мягко (TERM), через 5 с — жёстко: зависший при остановке сервер TERM иногда
# переживает.
ROOT="$(pwd)"
proc_cwd() {
  if [ -d "/proc/$1" ]; then readlink "/proc/$1/cwd" 2>/dev/null
  else lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p'; fi
}
stop_old() {
  local pid ports old=""
  for pid in $(pgrep -f 'farm\.server' 2>/dev/null || true); do
    [ "$pid" = "$$" ] && continue
    [ "$(proc_cwd "$pid")" = "$ROOT/backend" ] || continue
    # lsof возвращает 1, если слушающих сокетов нет: это ожидаемо для
    # зависшего сервера. Прочие ошибки не разрешают остановку процесса.
    ports="$({ lsof -nP -a -p "$pid" -iTCP -sTCP:LISTEN -Fn 2>/dev/null || [ "$?" -eq 1 ]; } | sed -n 's/^n.*://p')"
    # слушает, но не наш порт — это другая ферма
    if [ -n "$ports" ] && ! printf '%s\n' "$ports" | grep -qx "$PORT"; then continue; fi
    old="$old $pid"
  done
  [ -z "$old" ] && return 0
  say "Останавливаю старый сервер фермы (pid:${old})"
  kill $old 2>/dev/null || true
  for _ in $(seq 1 25); do
    kill -0 $old 2>/dev/null || return 0
    sleep 0.2
  done
  kill -9 $old 2>/dev/null || true
  sleep 0.5
}
stop_old
if command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  warn "Порт ${PORT} занят не фермой. Освободите его или задайте другой: FARM_PORT=8778 ./run.sh"
  exit 1
fi

stage 5 "Запуск"
say "Ферма поднимается на ${URL}"
( sleep 2; { command -v open >/dev/null && open "$URL"; } || { command -v xdg-open >/dev/null && xdg-open "$URL"; } || true ) >/dev/null 2>&1 &

# Сервер (backend/) сам раздаёт сайт (frontend/). Только API, без сайта:
# FARM_SERVE_FRONTEND=0 ./run.sh — тогда сайт поднимают отдельно:
# python3 frontend/dev_server.py
cd backend
exec "../$VENV/bin/python" -m farm.server
