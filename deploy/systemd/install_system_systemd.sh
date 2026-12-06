#!/usr/bin/env bash
set -euo pipefail
# Optional root installer for boot-persistent system systemd units.
DIR="${APP_DIR:-/opt/omega-bi-ml-assistant}"
RUN_USER="${SERVICE_USER:-$USER}"
for u in omega-ml-web omega-bi-mcp omega-lmos-agent; do
  sudo -u "$RUN_USER" XDG_RUNTIME_DIR="/run/user/$(id -u "$RUN_USER")" systemctl --user disable --now "${u}.service" 2>/dev/null || true
  sed -e "/^\[Service\]/a User=${RUN_USER}" -e 's/WantedBy=default.target/WantedBy=multi-user.target/' \
    "$DIR/deploy/systemd/${u}.service" | sudo tee "/etc/systemd/system/${u}.service" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now omega-ml-web.service omega-bi-mcp.service omega-lmos-agent.service
sudo loginctl enable-linger "$RUN_USER" || true
systemctl status omega-ml-web.service omega-bi-mcp.service omega-lmos-agent.service --no-pager
