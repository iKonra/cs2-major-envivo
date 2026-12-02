#!/usr/bin/env bash
# Instala el robot en vivo del Major como servicio (arranca solo, se reinicia si se cae).
# Uso:  sudo bash instalar.sh                                    (instalar o actualizar)
#       sudo bash instalar.sh nginx /etc/nginx/sites-enabled/SITIO   (además publica /cs2/live.json en ese sitio)
#       sudo bash instalar.sh desinstalar
set -euo pipefail
DIR=/opt/cs2-envivo
WEB=/var/www/cs2-envivo
SNIP=/etc/nginx/snippets/cs2-envivo.conf
SVC=cs2-envivo
SRC="$(cd "$(dirname "$0")/.." && pwd)"

if [ "$(id -u)" != "0" ]; then echo "Correlo con sudo: sudo bash $0"; exit 1; fi

if [ "${1:-}" = "desinstalar" ]; then
  systemctl disable --now "$SVC" 2>/dev/null || true
  rm -f "/etc/systemd/system/$SVC.service"; systemctl daemon-reload
  rm -rf "$DIR" "$WEB"
  for f in /etc/nginx/sites-enabled/*; do
    t="$(readlink -f "$f")"
    if grep -q "$SNIP" "$t" 2>/dev/null; then sed -i "\#$SNIP#d" "$t"; echo "Saqué la línea de $t"; fi
  done
  rm -f "$SNIP"
  if command -v nginx >/dev/null && nginx -t 2>/dev/null; then systemctl reload nginx; fi
  id cs2envivo >/dev/null 2>&1 && userdel cs2envivo || true
  echo "Desinstalado."; exit 0
fi

command -v python3 >/dev/null || { echo "Falta python3. Instalalo: apt install -y python3  (o dnf install -y python3)"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 8)' || { echo "Hace falta Python 3.8 o más nuevo."; exit 1; }

echo "1) Probando si este servidor llega a 1xBet y bo3.gg…"
python3 "$SRC/relay.py" --once | head -c 400; echo
echo

id cs2envivo >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin cs2envivo
mkdir -p "$DIR" "$WEB"; cp "$SRC/relay.py" "$DIR/relay.py"; chown -R cs2envivo: "$DIR" "$WEB"; chmod 755 "$WEB"

cat > "/etc/systemd/system/$SVC.service" <<EOF
[Unit]
Description=Robot en vivo PGL Major (1xBet + bo3.gg -> live.json + ntfy)
After=network-online.target
Wants=network-online.target

[Service]
User=cs2envivo
WorkingDirectory=$DIR
ExecStart=/usr/bin/env python3 -u $DIR/relay.py --siempre
Restart=always
RestartSec=10
# si 1xBet cambia de dominio, cambialo acá y corré: systemctl restart $SVC
Environment=XBET_DOMAIN=1xlite-05462.com
Environment=OUT_FILE=$WEB/live.json
Environment=DB_FILE=/var/lib/$SVC/hist.db
ReadWritePaths=$WEB
StateDirectory=$SVC
MemoryMax=80M
CPUQuota=20%
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "$SVC"; systemctl restart "$SVC"

if [ -d /etc/nginx ]; then
  mkdir -p /etc/nginx/snippets
  cat > "$SNIP" <<EOF
# Robot en vivo del Major: la página de GitHub lee este archivo cada 5 s
location = /cs2/live.json {
    alias $WEB/live.json;
    default_type application/json;
    add_header Access-Control-Allow-Origin "*" always;
    add_header Cache-Control "no-store" always;
}
EOF
fi

if [ "${1:-}" = "nginx" ]; then
  SITE="$(readlink -f "${2:?Decime el archivo del sitio, ej: /etc/nginx/sites-enabled/midominio.com}")"
  if grep -q "$SNIP" "$SITE"; then
    echo "nginx: $SITE ya tenía la línea."
  else
    grep -qE '^[[:space:]]*listen[[:space:]]+(\[::\]:)?443' "$SITE" || { echo "No encontré 'listen 443' en $SITE (¿tiene HTTPS?)."; exit 1; }
    BK="/root/$(basename "$SITE").antes-de-cs2-$(date +%Y%m%d-%H%M%S)"; cp "$SITE" "$BK"
    awk -v inc="    include $SNIP;" '{print} !done && /^[ \t]*listen[ \t]+(\[::\]:)?443/ {print inc; done=1}' "$BK" > "$SITE"
    if nginx -t; then
      systemctl reload nginx; echo "nginx: listo (copia de seguridad en $BK)."
    else
      cp "$BK" "$SITE"; echo "nginx -t falló: dejé $SITE como estaba."; exit 1
    fi
  fi
fi

sleep 6
systemctl --no-pager --lines=5 status "$SVC" || true
echo
echo "2) Listo. Quedó corriendo y arranca solo si se reinicia el servidor."
echo "   Ver qué hace:   journalctl -u $SVC -f"
echo "   Reiniciar:      systemctl restart $SVC"
echo "   Desinstalar:    sudo bash $0 desinstalar"
echo "   Historial:      /var/lib/$SVC/hist.db (sqlite: tablas live, pre, eco)"
if [ -f "$WEB/live.json" ]; then echo "   Archivo en vivo: $WEB/live.json ($(stat -c %s "$WEB/live.json") bytes)"; fi
