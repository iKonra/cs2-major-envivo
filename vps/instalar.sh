#!/usr/bin/env bash
# Instala el robot en vivo del Major como servicio (arranca solo, se reinicia si se cae).
# Uso:  sudo bash instalar.sh            (instalar o actualizar)
#       sudo bash instalar.sh desinstalar
set -euo pipefail
DIR=/opt/cs2-envivo
SVC=cs2-envivo
SRC="$(cd "$(dirname "$0")/.." && pwd)"

if [ "$(id -u)" != "0" ]; then echo "Correlo con sudo: sudo bash $0"; exit 1; fi

if [ "${1:-}" = "desinstalar" ]; then
  systemctl disable --now "$SVC" 2>/dev/null || true
  rm -f "/etc/systemd/system/$SVC.service"; systemctl daemon-reload
  rm -rf "$DIR"; id cs2envivo >/dev/null 2>&1 && userdel cs2envivo || true
  echo "Desinstalado."; exit 0
fi

command -v python3 >/dev/null || { echo "Falta python3. Instalalo: apt install -y python3  (o dnf install -y python3)"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 8)' || { echo "Hace falta Python 3.8 o más nuevo."; exit 1; }

echo "1) Probando si este servidor llega a 1xBet y bo3.gg…"
python3 "$SRC/relay.py" --once | head -c 400; echo
echo

id cs2envivo >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin cs2envivo
mkdir -p "$DIR"; cp "$SRC/relay.py" "$DIR/relay.py"; chown -R cs2envivo: "$DIR"

cat > "/etc/systemd/system/$SVC.service" <<EOF
[Unit]
Description=Robot en vivo PGL Major (1xBet + bo3.gg -> ntfy)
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
systemctl enable --now "$SVC"
sleep 3
systemctl --no-pager --lines=5 status "$SVC" || true
echo
echo "2) Listo. Quedó corriendo y arranca solo si se reinicia el servidor."
echo "   Ver qué hace:   journalctl -u $SVC -f"
echo "   Reiniciar:      systemctl restart $SVC"
echo "   Desinstalar:    sudo bash $0 desinstalar"
