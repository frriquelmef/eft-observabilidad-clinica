# Anexo · Guía de despliegue y captura de evidencias (AWS Learner Lab)

Tiempo estimado: 60-90 min (incluye ~20 min esperando que se acumulen métricas).
Región: **us-east-1** (la API publica ahí sus métricas FinOps).

## 1. Repositorio
1. Crear el repositorio **público** `eft-observabilidad-clinica` en GitHub.
2. Subir el contenido de esta carpeta (`git add . && git commit -m "EFT" && git push`).

## 2. Security Group `eft-clinica-sg` (AWS no permite nombres que empiecen con "sg-")
| Tipo | Puerto | Origen | Para qué |
|---|---|---|---|
| SSH | 22 | Mi IP | Administración |
| TCP | 3000 | Mi IP | Grafana |
| TCP | 9090 | Mi IP | Prometheus (consultas PromQL) |

No se abren 5000 (API) ni 9100 (node_exporter): solo se consumen dentro de la EC2.

## 3. Instancia EC2
- Nombre: `eft-clinica-observabilidad` · AMI **Ubuntu Server 24.04** · **t2.small** · key pair `vockey`
- Almacenamiento: **20 GB gp3** · Security group: `eft-clinica-sg`
- Advanced details → IAM instance profile: **LabInstanceProfile** (sin esto no hay CloudWatch)
- Advanced details → User data: pegar `infraestructura/user-data.sh`
- Tags (marcar *Instances* y *Volumes*):

| Key | Value |
|---|---|
| Proyecto | EFT-ADY1103 |
| Rubro | Clinica |
| Servicio | Admision-Triaje |
| Environment | Production |
| CentroCosto | TI-Clinica-Observabilidad |
| Owner | FRiquelme |
| Componente | Observabilidad |

> **Cómo se hizo en la prueba real (14-12-2026):** el Security Group y la EC2 se crearon con AWS CLI desde **CloudShell**, porque la terminal del Learner Lab no tiene permisos de EC2. Al user-data se le agregaron dos líneas finales (clonar el repo y ejecutar `infraestructura/deploy.sh` como `ubuntu`), así la instancia quedó desplegada sola en ~5 minutos. Luego se ejecutó `setup_cloudwatch.sh` por EC2 Instance Connect.

## 4. Instalación (EC2 Instance Connect o SSH)
```bash
cat ~/bootstrap_ok.txt                 # debe decir BOOTSTRAP EFT CLINICA OK (esperar ~3 min)
git clone https://github.com/<tu-usuario>/eft-observabilidad-clinica.git
cd eft-observabilidad-clinica
bash infraestructura/deploy.sh
bash cloudwatch/setup_cloudwatch.sh tu_correo@duocuc.cl   # luego CONFIRMAR el correo de AWS
```
Verificaciones rápidas:
```bash
curl -s localhost:5000/metrics | grep api_business_context      # rubro="Clinica"
systemctl status eft-api eft-carga --no-pager
sudo docker ps                                                  # prometheus, grafana, node-exporter
aws logs test-metric-filter --filter-pattern '{ $.status_code >= 500 }' \
  --log-event-messages "$(grep '"status_code": 500' app/transactions.log | tail -1)"
```

## 5. Dejar acumular datos (15-20 min) y revisar
- Grafana `http://IP:3000` → carpeta **EFT Clínica - Observabilidad** (3 dashboards).
- Prometheus `http://IP:9090/alerts` → reglas cargadas.
- CloudWatch → Dashboards → `EFT-Clinica-Observabilidad-Centralizada`.

## 6. Simular el incidente y capturar evidencias
```bash
curl -X POST localhost:5000/simulate_downtime     # ACTIVA el SEV-1
# ... mantener 6-8 minutos ...
curl -X POST localhost:5000/simulate_downtime     # RECUPERA
```
| Evidencia | Archivo |
|---|---|
| GIF dashboard Infraestructura (antes → caída → recuperación) | `evidencias/dashboards_dinamicos/infraestructura.gif` |
| GIF dashboard Negocio | `evidencias/dashboards_dinamicos/negocio.gif` |
| GIF dashboard Costos y Pérdidas | `evidencias/dashboards_dinamicos/costos_finops.gif` |
| Correo SNS de alarma | `evidencias/alarmas_sns/alerta_correo.png` |
| Lista de alarmas en ALARM | `evidencias/alarmas_sns/alarmas_cloudwatch.png` |
| Consultas PromQL 1-5 en Prometheus (Graph) durante la caída | `evidencias/promql/consulta_1.png` … `consulta_5.png` |
| Dashboard CloudWatch centralizado | `evidencias/cloudwatch/dashboard_centralizado.png` |
| Metric filters del log group | `evidencias/cloudwatch/metric_filters.png` |
| Tags en Tag Editor (Resource Groups) | `evidencias/finops/tags_recursos.png` |
| Panel de anomalía de costo | `evidencias/finops/anomalia_cloudwatch_dev.png` |

Los GIF del repositorio se grabaron en modo kiosco de Grafana (`&kiosk`), con una captura cada ~10 s y rango "Last 10-15 minutes". Cualquier grabador sirve (por ejemplo, ScreenToGif en Windows).
Para tener los 3 GIF se puede repetir el incidente una vez por dashboard (cada ciclo ~8 min).

**Importante:** si la API se reinicia, vuelve al rubro Banco. Repetir solo:
`curl -X POST -H "Content-Type: application/json" -d '{"sector":"2"}' localhost:5000/seed_finops`

## 7. Limpieza
```bash
sudo systemctl stop eft-carga eft-api && cd infraestructura && sudo docker compose down
```
EC2 → Terminate · borrar alarmas, dashboard, log group y tópico SNS · AWS Academy → **End Lab**.
