#!/bin/bash
# =============================================================================
# user-data.sh - Arranque automático de la EC2 (Ubuntu 24.04, t2.small)
# Pegar en: EC2 > Launch instance > Advanced details > User data
# Instala: Docker + Compose, Python venv, AWS CLI v2 y CloudWatch Agent.
# Log de ejecución: /var/log/cloud-init-output.log
# =============================================================================
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

# 1) Paquetes base: Docker (stack Prometheus/Grafana), Python (API), utilidades
apt-get update -y
apt-get install -y docker.io docker-compose-v2 git python3-venv python3-pip unzip curl jq
systemctl enable --now docker
usermod -aG docker ubuntu          # permite usar docker sin sudo

# 2) AWS CLI v2 (para setup_cloudwatch.sh)
curl -sSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o /tmp/awscliv2.zip
unzip -q /tmp/awscliv2.zip -d /tmp && /tmp/aws/install --update

# 3) Amazon CloudWatch Agent (paquete oficial para Ubuntu)
curl -sSL "https://amazoncloudwatch-agent.s3.amazonaws.com/ubuntu/amd64/latest/amazon-cloudwatch-agent.deb" \
     -o /tmp/amazon-cloudwatch-agent.deb
dpkg -i -E /tmp/amazon-cloudwatch-agent.deb

# 4) Zona horaria de Chile para que logs y dashboards coincidan con la demo
timedatectl set-timezone America/Santiago

echo "BOOTSTRAP EFT CLINICA OK" > /home/ubuntu/bootstrap_ok.txt
