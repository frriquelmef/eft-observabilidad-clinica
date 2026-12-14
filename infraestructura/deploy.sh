#!/usr/bin/env bash
# =============================================================================
# deploy.sh - Despliegue completo en la EC2 (ejecutar como ubuntu, desde la
# raíz del repo):   bash infraestructura/deploy.sh
# Orden recomendado por el docente: API -> FinOps -> carga -> (incidente)
# =============================================================================
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"

echo "== 1. Entorno virtual de Python y dependencias =="
python3 -m venv venv
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -r app/requirements.txt

echo "== 2. API como servicio systemd =="
sudo cp infraestructura/systemd/eft-api.service infraestructura/systemd/eft-carga.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now eft-api
for i in $(seq 1 20); do curl -sf localhost:5000/metrics >/dev/null && break; sleep 1; done
echo "API arriba en :5000"

echo "== 3. Rubro Clínica (sector 2) + historial FinOps en CloudWatch =="
# OJO: el rubro vive en memoria. Si la API se reinicia, vuelve a 'Banco'
# y hay que repetir este paso.
curl -s -X POST -H "Content-Type: application/json" -d '{"sector": "2"}' localhost:5000/seed_finops; echo

echo "== 4. Generador de carga =="
sudo systemctl enable --now eft-carga

echo "== 5. Stack Prometheus + Grafana + node_exporter =="
cd infraestructura && sudo docker compose up -d && cd ..

echo "== 6. CloudWatch Agent (logs + CPU/RAM/disco) =="
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl \
  -a fetch-config -m ec2 -s -c file:"$REPO/cloudwatch/amazon-cloudwatch-agent.json"

IP=$(curl -s -H "X-aws-ec2-metadata-token: $(curl -s -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')" \
     http://169.254.169.254/latest/meta-data/public-ipv4)
echo
echo "Grafana:    http://$IP:3000   (admin / CambiarEsta2026)"
echo "Prometheus: http://$IP:9090"
echo "Siguiente:  bash cloudwatch/setup_cloudwatch.sh tu_correo@duocuc.cl"
