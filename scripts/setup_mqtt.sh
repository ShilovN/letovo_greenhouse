#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] || { echo 'Создайте .env из .env.example'; exit 1; }
set -a
. ./.env
set +a
[ -n "${MQTT_BACKEND_PASSWORD:-}" ] || { echo 'Укажите MQTT_BACKEND_PASSWORD'; exit 1; }
[ "$#" -eq 1 ] || { echo 'Usage: scripts/setup_mqtt.sh DEVICE_ID'; exit 1; }
device="$1"
case "$device" in *[!a-zA-Z0-9_-]*|''|backend) echo 'Некорректный ID'; exit 1;; esac
printf 'Пароль MQTT для %s: ' "$device"
stty -echo
read -r device_password
stty echo
printf '\n'
[ -n "$device_password" ] || exit 1
mkdir -p mosquitto/config
touch mosquitto/config/passwords mosquitto/config/acl
docker run --rm -v "$(pwd)/mosquitto/config:/config" eclipse-mosquitto:2 mosquitto_passwd -b /config/passwords backend "$MQTT_BACKEND_PASSWORD"
docker run --rm -v "$(pwd)/mosquitto/config:/config" eclipse-mosquitto:2 mosquitto_passwd -b /config/passwords "$device" "$device_password"
if ! grep -q '^user backend$' mosquitto/config/acl; then
  printf 'user backend\ntopic read greenhouse/+/telemetry\ntopic read greenhouse/+/status\ntopic write greenhouse/+/ack\ntopic read $SYS/broker/uptime\n\n' >> mosquitto/config/acl
fi
if ! grep -Fxq "user $device" mosquitto/config/acl; then
  printf 'user %s\ntopic write greenhouse/%s/telemetry\ntopic write greenhouse/%s/status\ntopic read greenhouse/%s/ack\n\n' "$device" "$device" "$device" "$device" >> mosquitto/config/acl
fi
chmod 644 mosquitto/config/passwords mosquitto/config/acl
echo 'Учётные данные записаны; после изменения перезапустите mqtt.'
