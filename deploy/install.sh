#!/usr/bin/env bash
# Erstinstallation auf dem VPS (als Benutzer posoc, im Repo-Ordner aufrufen: bash deploy/install.sh)
# - legt .env mit zufaelligem Datenbank-Passwort an (falls nicht vorhanden)
# - erzeugt das Zertifikat fuer die Microsoft-App-Registrierung (falls nicht vorhanden)
# - startet Datenbank und API. Der Abholer startet erst, wenn die App-Registrierung eingetragen ist.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  pw=$(openssl rand -hex 24)
  sed -e "s/CHANGE_ME/$pw/g" .env.example > .env
  chmod 600 .env
  echo ".env angelegt"
fi

mkdir -p secrets && chmod 700 secrets
if [ ! -f secrets/graph_cert.pem ]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 730 -subj "/CN=PoS-PoC-Ablage" \
    -keyout secrets/key.pem -out secrets/cert.pem 2>/dev/null
  cat secrets/key.pem secrets/cert.pem > secrets/graph_cert.pem
  chmod 600 secrets/key.pem secrets/graph_cert.pem
  echo "Zertifikat erzeugt"
fi
if grep -q '^SESSION_SECRET=$' .env; then
  sed -i "s/^SESSION_SECRET=$/SESSION_SECRET=$(openssl rand -hex 32)/" .env
fi
# Container laufen als uid 10001: Schluessel ihm geben (ohne sudo, ueber Docker)
docker run --rm -v "$PWD/secrets:/s" alpine chown 10001 /s/graph_cert.pem
thumb=$(openssl x509 -in secrets/cert.pem -noout -fingerprint -sha1 | sed 's/.*=//;s/://g')
if grep -q '^CLIENT_CERT_THUMBPRINT=$' .env; then
  sed -i "s/^CLIENT_CERT_THUMBPRINT=$/CLIENT_CERT_THUMBPRINT=$thumb/" .env
fi

cd deploy
docker compose --env-file ../.env up -d --build db api
sleep 5
echo
echo "== Status =="
curl -s localhost:8000/health || echo "API startet noch, in einer Minute erneut pruefen: curl localhost:8000/health"
echo
echo "== Oeffentlicher Teil des Zertifikats (fuer die App-Registrierung, darf geteilt werden) =="
cat ../secrets/cert.pem
