#!/usr/bin/env bash
# =============================================================================
# setup_cloudwatch.sh - Crea toda la capa AWS de observabilidad de la Clínica
# Se ejecuta UNA vez desde la EC2 (usa el rol LabRole de la instancia):
#   bash cloudwatch/setup_cloudwatch.sh tu_correo@duocuc.cl
#
# Crea:  SNS (correo) -> Log group + 5 metric filters -> 5 alarmas -> Dashboard
# Todos los recursos que admiten etiquetas quedan con la taxonomía FinOps.
# Es idempotente: se puede volver a ejecutar sin duplicar recursos.
# =============================================================================
set -euo pipefail

EMAIL="${1:?Uso: bash setup_cloudwatch.sh correo@dominio.cl}"
REGION="us-east-1"                         # misma región que usa app.py
LOG_GROUP="/eft/clinica/transactions"      # definido en amazon-cloudwatch-agent.json
NS_APP="EFT/Clinica"                       # namespace de las métricas desde logs
TOPIC_NAME="eft-clinica-alertas-soporte"
DASHBOARD_NAME="EFT-Clinica-Observabilidad-Centralizada"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
export AWS_DEFAULT_REGION="$REGION"

# --- Taxonomía FinOps (misma para todos los recursos) -------------------------
TAGS_KV=(Proyecto=EFT-ADY1103 Rubro=Clinica Servicio=Admision-Triaje \
         Environment=Production CentroCosto=TI-Clinica-Observabilidad Owner=FRiquelme)
TAGS_SNS=$(printf 'Key=%s,Value=%s ' $(printf '%s\n' "${TAGS_KV[@]}" | tr '=' ' '))
TAGS_CW="$TAGS_SNS"

# --- Datos de la instancia vía IMDSv2 ---------------------------------------
TOKEN=$(curl -s -X PUT "http://169.254.169.254/latest/api/token" -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
INSTANCE_ID=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/instance-id)
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "[i] Cuenta: $ACCOUNT_ID | Instancia: $INSTANCE_ID | Región: $REGION"

# =============================================================================
# 1) SNS: canal de notificación automática al soporte
# =============================================================================
TOPIC_ARN=$(aws sns create-topic --name "$TOPIC_NAME" --tags $TAGS_SNS --query TopicArn --output text)
EXISTE=$(aws sns list-subscriptions-by-topic --topic-arn "$TOPIC_ARN" \
          --query "Subscriptions[?Endpoint=='$EMAIL'] | length(@)" --output text)
if [ "$EXISTE" = "0" ]; then
  aws sns subscribe --topic-arn "$TOPIC_ARN" --protocol email --notification-endpoint "$EMAIL" >/dev/null
  echo "[!] Revisa $EMAIL y CONFIRMA la suscripción (sin eso no llegan las alertas)."
fi
echo "[✓] SNS: $TOPIC_ARN"

# =============================================================================
# 2) Log group (el agente lo crea solo, pero aquí fijamos retención y tags)
# =============================================================================
aws logs create-log-group --log-group-name "$LOG_GROUP" 2>/dev/null || true
aws logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days 30
aws logs tag-resource --resource-arn "arn:aws:logs:$REGION:$ACCOUNT_ID:log-group:$LOG_GROUP" \
    --tags "$(printf '"%s":"%s",' $(printf '%s\n' "${TAGS_KV[@]}" | tr '=' ' ') | sed 's/,$//; s/^/{/; s/$/}/')"
echo "[✓] Log group $LOG_GROUP (retención 30 días)"

# =============================================================================
# 3) Metric filters: convierten cada línea JSON del log en métricas de negocio
#    y de infraestructura (procesamiento de logs en tiempo real, IL 3.2)
# =============================================================================
crear_filtro () {   # nombre  patrón  métrica  valor
  aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name "$1" \
    --filter-pattern "$2" \
    --metric-transformations metricName="$3",metricNamespace="$NS_APP",metricValue="$4",defaultValue=0,unit="${5:-Count}"
  echo "[✓] Metric filter $1 -> $NS_APP/$3"
}
# Solo existen en el SEV-1: timeout de BD (503) o deadlock. Línea base = 0.
crear_filtro "clinica-errores-criticos-bd" \
  '{ ($.status_code = 503) || ($.message = "CRITICAL: Deadlock detected") }' "ErroresCriticos" "1"
# Todos los errores de servidor (incluye los crónicos 500/501).
crear_filtro "clinica-errores-5xx" '{ $.status_code >= 500 }' "Errores5xx" "1"
# Total de peticiones: denominador para la tasa de error.
crear_filtro "clinica-total-peticiones" '{ $.latency_ms >= 0 }' "TotalPeticiones" "1"
# Triajes registrados con éxito (métrica de negocio).
crear_filtro "clinica-triajes-exitosos" '{ $.status_code = 200 }' "TriajesExitosos" "1"
# Latencia real de cada transacción, extraída del campo latency_ms.
aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name "clinica-latencia-ms" \
  --filter-pattern '{ $.latency_ms > 0 }' \
  --metric-transformations metricName=LatenciaMs,metricNamespace="$NS_APP",metricValue='$.latency_ms',unit=Milliseconds
echo "[✓] Metric filter clinica-latencia-ms -> $NS_APP/LatenciaMs"

# =============================================================================
# 4) Alarmas (todas notifican al SNS, también cuando vuelven a OK)
# =============================================================================
ACCIONES=(--alarm-actions "$TOPIC_ARN" --ok-actions "$TOPIC_ARN")

# 4.1 SEV-1: errores críticos de BD. 5 o más en 1 minuto = incidente.
aws cloudwatch put-metric-alarm --alarm-name "Clinica-SEV1-ErroresCriticosBD" \
  --alarm-description "SEV-1: timeouts/deadlocks de BD en admisión y triaje. Pérdida estimada 950 USD/min." \
  --namespace "$NS_APP" --metric-name ErroresCriticos --statistic Sum --period 60 \
  --evaluation-periods 1 --datapoints-to-alarm 1 --threshold 5 \
  --comparison-operator GreaterThanOrEqualToThreshold --treat-missing-data notBreaching \
  "${ACCIONES[@]}" --tags $TAGS_CW

# 4.2 Latencia promedio sobre 3 s durante 2 minutos seguidos.
aws cloudwatch put-metric-alarm --alarm-name "Clinica-LatenciaPromedio-Critica" \
  --alarm-description "Latencia promedio del triaje sobre 3000 ms (2 de 2 minutos)." \
  --namespace "$NS_APP" --metric-name LatenciaMs --statistic Average --period 60 \
  --evaluation-periods 2 --datapoints-to-alarm 2 --threshold 3000 \
  --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching \
  "${ACCIONES[@]}" --tags $TAGS_CW

# 4.3 Tasa de error 5xx (%) con metric math: 100 * Errores5xx / TotalPeticiones.
aws cloudwatch put-metric-alarm --alarm-name "Clinica-TasaError5xx-Critica" \
  --alarm-description "Más del 50 % de las peticiones fallan con 5xx (línea base ~20 %)." \
  --evaluation-periods 2 --datapoints-to-alarm 2 --threshold 50 \
  --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching \
  --metrics '[
    {"Id":"tasa","Expression":"100*m1/m2","Label":"Tasa error 5xx (%)","ReturnData":true},
    {"Id":"m1","MetricStat":{"Metric":{"Namespace":"'"$NS_APP"'","MetricName":"Errores5xx"},"Period":60,"Stat":"Sum"},"ReturnData":false},
    {"Id":"m2","MetricStat":{"Metric":{"Namespace":"'"$NS_APP"'","MetricName":"TotalPeticiones"},"Period":60,"Stat":"Sum"},"ReturnData":false}
  ]' "${ACCIONES[@]}" --tags $TAGS_CW

# 4.4 CPU del host sobre 85 % por 3 minutos (síntoma del post-mortem).
aws cloudwatch put-metric-alarm --alarm-name "Clinica-CPU-Host-Alta" \
  --alarm-description "CPU de la EC2 de admisión sobre 85 % por 3 minutos." \
  --namespace "EFT/Clinica/Host" --metric-name cpu_usage_active \
  --dimensions Name=InstanceId,Value="$INSTANCE_ID" Name=cpu,Value=cpu-total \
  --statistic Average --period 60 --evaluation-periods 3 --datapoints-to-alarm 3 --threshold 85 \
  --comparison-operator GreaterThanThreshold --treat-missing-data missing \
  "${ACCIONES[@]}" --tags $TAGS_CW

# 4.5 FinOps: costo anómalo de CloudWatch en Development (guardrail de gasto).
aws cloudwatch put-metric-alarm --alarm-name "FinOps-CloudWatchDev-CostoAnomalo" \
  --alarm-description "Costo horario de CloudWatch en Development sobre 1 USD/h (normal 0,10-0,60)." \
  --namespace "EFT/FinOpsLab/Billing" --metric-name HourlyEstimatedCharge \
  --dimensions Name=Service,Value=AmazonCloudWatch Name=Region,Value=us-east-1 Name=Environment,Value=Development \
  --statistic Average --period 3600 --evaluation-periods 1 --threshold 1 \
  --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching \
  "${ACCIONES[@]}" --tags $TAGS_CW
echo "[✓] 5 alarmas creadas"

# =============================================================================
# 5) Presupuesto (AWS Budgets). En Learner Lab suele estar bloqueado: no es error.
# =============================================================================
aws budgets create-budget --account-id "$ACCOUNT_ID" --budget '{
  "BudgetName":"EFT-Clinica-Observabilidad-Mensual","BudgetLimit":{"Amount":"30","Unit":"USD"},
  "TimeUnit":"MONTHLY","BudgetType":"COST",
  "CostFilters":{"TagKeyValue":["user:Proyecto$EFT-ADY1103"]}}' \
  --notifications-with-subscribers '[{"Notification":{"NotificationType":"FORECASTED","ComparisonOperator":"GREATER_THAN","Threshold":80,"ThresholdType":"PERCENTAGE"},
     "Subscribers":[{"SubscriptionType":"SNS","Address":"'"$TOPIC_ARN"'"}]}]' 2>/dev/null \
  && echo "[✓] Presupuesto mensual de 30 USD creado" \
  || echo "[i] AWS Budgets no disponible en este entorno (Learner Lab). Se documenta en el README."

# =============================================================================
# 6) Dashboard unificado de CloudWatch
# =============================================================================
sed -e "s/__REGION__/$REGION/g" -e "s/__INSTANCE_ID__/$INSTANCE_ID/g" -e "s/__ACCOUNT_ID__/$ACCOUNT_ID/g" \
    "$SCRIPT_DIR/dashboard_cloudwatch.json" > /tmp/dashboard_body.json
aws cloudwatch put-dashboard --dashboard-name "$DASHBOARD_NAME" --dashboard-body file:///tmp/dashboard_body.json >/dev/null
echo "[✓] Dashboard: https://$REGION.console.aws.amazon.com/cloudwatch/home?region=$REGION#dashboards/dashboard/$DASHBOARD_NAME"
echo "Listo."
