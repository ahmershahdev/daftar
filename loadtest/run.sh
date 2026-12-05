#!/usr/bin/env bash
# Usage: loadtest/run.sh a|b|c [users] [duration] [stress]
#   a: one web container (3 workers)   b: two web containers behind nginx (3 workers each)
#   c: one web container with 6 workers (same total as b, no load balancing)
set -euo pipefail
cd "$(dirname "$0")"
variant=${1:-a}; users=${2:-20}; duration=${3:-3m}; stress=${4:-}
export MSYS_NO_PATHCONV=1

if [ ! -f .env ]; then
  py() { docker run --rm python:3.14-slim python -c "$1"; }
  {
    echo "DJANGO_SECRET_KEY=$(py 'import secrets; print(secrets.token_urlsafe(50))')"
    echo "FIELD_ENCRYPTION_KEYS=$(docker run --rm python:3.14-slim sh -c 'pip -q install cryptography >/dev/null 2>&1; python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"')"
    echo "POSTGRES_PASSWORD=$(py 'import secrets; print(secrets.token_urlsafe(24))')"
    echo "LOADTEST_STAFF_PASSWORD=$(py 'import secrets; print(secrets.token_urlsafe(18))')"
    echo "DJANGO_ALLOWED_HOSTS=lb,localhost,127.0.0.1"
    echo "DJANGO_CSRF_TRUSTED_ORIGINS=https://lb,https://localhost:8443"
    echo "SITE_URL=https://lb"
    echo "TRUSTED_PROXY_COUNT=1"
    echo "CLAMAV_REQUIRED=false"
    echo "TWO_FACTOR_REQUIRED_FOR_STAFF=false"
    echo "DJANGO_SETTINGS_MODULE=config.settings.prod"
  } > .env
fi
if [ ! -f certs/cert.pem ]; then
  mkdir -p certs
  docker run --rm -v "$PWD/certs:/certs" alpine/openssl req -x509 -newkey rsa:2048 -nodes -days 7 \
    -subj "/CN=lb" -keyout /certs/key.pem -out /certs/cert.pem 2>/dev/null
fi
set -a; . ./.env; set +a

case $variant in
  a) export NGINX_CONF=nginx-one.conf WORKERS=3 WEB_CPUS=1.5; profiles=() ;;
  b) export NGINX_CONF=nginx-two.conf WORKERS=3 WEB_CPUS=1.5; profiles=(--profile two) ;;
  c) export NGINX_CONF=nginx-one.conf WORKERS=6 WEB_CPUS=3; profiles=() ;;
esac

docker compose "${profiles[@]}" up -d --build --force-recreate --remove-orphans db redis web1 lb ${profiles:+web2}
docker compose exec -T web1 python manage.py migrate --noinput >/dev/null
docker compose exec -T web1 python manage.py shell -c "$(cat seed.py)"
docker compose up -d worker
until docker compose exec -T lb wget -q --no-check-certificate -O /dev/null https://127.0.0.1/healthz; do sleep 1; done

mkdir -p results
label="${variant}-${users}u${stress:+-stress}"
docker compose --profile run run --rm -e STRESS="${stress:+1}" -e LIGHT="$( [ "$users" = 5 ] && echo 1 )" locust \
  -f "$( [ -n "$stress" ] && echo stress.py || echo locustfile.py )" --host https://lb --headless \
  $( [ -z "$stress" ] && echo "-u $users -r 4 -t $duration" ) \
  --csv "results/$label" --html "results/$label.html" --only-summary 2>&1 | tee "results/$label.log" | grep -E "SUMMARY|Aggregated|Error|error" || true
docker stats --no-stream --format "{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}" | grep daftar-loadtest | tee -a "results/$label.log"
