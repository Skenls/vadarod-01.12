#!/bin/sh
set -eu

is_authenticated() {
  out="$(npx expo whoami 2>/dev/null || true)"
  [ -n "$out" ] && ! printf '%s' "$out" | grep -qi "not logged in"
}

if ! is_authenticated; then
  if [ -n "${EXPO_USERNAME:-}" ] && [ -n "${EXPO_PASSWORD:-}" ]; then
    echo "Expo: вход по EXPO_USERNAME/EXPO_PASSWORD..."
    if [ -n "${EXPO_OTP:-}" ]; then
      printf '%s\n' "$EXPO_PASSWORD" | npx expo login --no-browser -u "$EXPO_USERNAME" -p - --otp "$EXPO_OTP"
    else
      printf '%s\n' "$EXPO_PASSWORD" | npx expo login --no-browser -u "$EXPO_USERNAME" -p -
    fi
  elif [ -t 0 ]; then
    echo "Expo: авторизация не найдена, запуск интерактивного входа (expo login --no-browser)..."
    npx expo login --no-browser
  else
    echo "Expo: не авторизован (нет TTY и не заданы EXPO_TOKEN / EXPO_USERNAME+EXPO_PASSWORD). Запуск без аккаунта..." >&2
  fi
fi

exec "$@"
