# Plan de mejora de observabilidad · Clínica (Sector Salud)
### Evaluación Final Transversal · ADY1103 Monitoreo y Observabilidad · Duoc UC
**Estudiante:** Francisco Riquelme Ferreira · **Rol:** Ingeniero de Observabilidad e Infraestructura · **Incidente:** SEV-1 (Nivel 1)

---

## Declaración de uso de Inteligencia Artificial

| Ítem | Detalle |
|---|---|
| Herramienta | Claude (Anthropic)|
| Propósito | Apoyo en la redacción de archivos de configuración (Prometheus, reglas de alerta, dashboards de Grafana, CloudWatch Agent, scripts de despliegue) y en la estructura de este informe. El despliegue en AWS, la ejecución del incidente, las capturas y la defensa oral son trabajo propio. |
| Prompts utilizados | 1) Apóyame con la redacción de estos archivos de configuración que debo desplegar en AWS. 2) Ayúdame en la estructuración de este informe. 3) Ordena los archivos a cargar a github. 4) Valida que la documentación sea correcta acorde a la rubrica del trabajo .|

---

## Contenido
1. [Introducción](#1-introducción)
2. [Planteamiento del problema](#2-planteamiento-del-problema)
3. [Objetivos de la observabilidad](#3-objetivos-de-la-observabilidad)
4. [Desarrollo de la solución](#4-desarrollo-de-la-solución)
5. [Conclusiones](#5-conclusiones)
- [Anexo A · Estructura del repositorio](#anexo-a--estructura-del-repositorio)
- [Anexo B · Despliegue reproducible](docs/despliegue.md)

---

## 1. Introducción

La empresa del caso es una **clínica privada** cuyo sistema de **admisión, triaje y agendamiento** recibe a los pacientes, evalúa su urgencia y los deriva a **Cardiología, Pediatría o Medicina General**. Cada triaje registrado se transforma en una consulta facturable y en un médico asignado; cada triaje que falla es un paciente esperando sin atención.

El flujo transaccional tiene tres pasos expuestos como API: `/api/auth` (identificación del paciente) → `/api/process` (evaluación inicial / triaje) → `/api/confirm` (creación de la consulta). La plataforma corre en AWS (Amazon EC2, Amazon S3 y CloudWatch, según el perfil de costos del rubro).

En este informe se diseña, implementa y justifica una **plataforma de observabilidad híbrida** (Prometheus + Grafana open source, y Amazon CloudWatch + SNS) para que un incidente como el ocurrido se detecte en minutos y su costo sea visible para la gerencia.

---

## 2. Planteamiento del problema

### 2.1 Lo que dice el post-mortem
Durante un peak de afluencia de pacientes los servidores de admisión colapsaron. **No existían dashboards ni alertas**, por lo que el equipo técnico no detectó la saturación a tiempo. El módulo de evaluación inicial dejó de responder y falló la creación de consultas, dejando pacientes sin derivar y especialistas ociosos.

| Síntoma registrado | Evidencia técnica esperada |
|---|---|
| Tasa de éxito del registro de triaje bajo **99,85 %**, con errores de conexión y pérdida de datos | Errores HTTP 500/503, mensajes `Database connection timeout` / `Deadlock detected` |
| Tiempo de espera de pacientes sobre el **SLA** de atención | Latencia de la API disparada; KPI `PatientWaitTimeSecs` fuera de norma |
| **CPU al 100 %** sostenido sin ninguna alerta | Saturación de host / pool de conexiones a BD |

### 2.2 Impacto económico

| Concepto | Valor |
|---|---|
| Duración de la caída | 57 minutos |
| Pérdida por minuto | 950 USD (consultas no facturadas, capacidad médica ociosa pagada, multas regulatorias) |
| **Pérdida total** | **54.150 USD** (57 × 950) |

> **Observación:** el documento indica 64.150 USD como total, pero 57 × 950 = 54.150 USD. Este informe usa el valor calculado; con la cifra del documento el beneficio de la propuesta es aún mayor.

### 2.3 Acuerdos (SLA) e indicadores (SLI/SLO) afectados

| Indicador | SLI (cómo se mide) | SLO / SLA | Estado durante el incidente |
|---|---|---|---|
| **Disponibilidad del triaje** | Triajes exitosos / triajes totales | **SLO 99,85 %** mensual (post-mortem) | Cayó a 0 % |
| **Latencia de la API** | p95 de `http_request_duration_seconds` | p95 < 0,8 s | Subió a 3-8 s por petición |
| **Tiempo de espera del paciente** | `business_kpi_value{kpi_name="PatientWaitTimeSecs"}` | SLA ≤ 30 min (supuesto del caso) | Peaks fuera de norma |
| **Saturación de BD** | `db_connection_pool_active` | < 80 % | 95-100 % |

**Error budget:** un SLO de 99,85 % mensual permite 0,15 % de falla = **64,8 minutos al mes**. El incidente de 57 minutos consumió **88 % del presupuesto mensual en un solo evento**.

### 2.4 Comportamiento anómalo observado en el simulador

Al reproducir el sistema con el script del docente (rubro `sector: 2`, Clínica) se observaron dos comportamientos:

| Estado | Latencia por petición | Errores | Pool BD | Lag Kafka |
|---|---|---|---|---|
| Operación "normal" | 0,1-0,6 s | **~20 % 5xx crónicos** (500 `KeyError 'missing_key'`, 501 ruteo a pasarela) + ~10 % 460 de negocio | 5-20 % | 0-5 |
| Incidente SEV-1 | **3-8 s** | 100 % 500/503 (`Database connection timeout`, `Deadlock detected`) | **95-100 %** | crece sin control |

**Hallazgo:** incluso fuera del incidente el sistema **no cumple el SLO de 99,85 %** (tasa de éxito de triaje de ~68 % en las pruebas). Hay defectos de software crónicos que el equipo no veía por falta de observabilidad. Las alertas se calibran **por encima de esa línea base** para no generar fatiga de alertas, y se recomienda corregir esos errores como deuda técnica prioritaria.

**Limitación del simulador:** el SEV-1 se simula con esperas (`sleep`), no con consumo de procesador, por lo que la CPU del host no sube durante la prueba. Igualmente se monitorea y alerta la CPU real (node_exporter y CloudWatch Agent) porque es un síntoma explícito del post-mortem.

**Diferencia con la documentación:** el README del docente lista `business_volume_usd_total`, pero la API expone los KPI del rubro como `business_kpi_value{kpi_name=...}` (`AppointmentsCreated`, `PatientWaitTimeSecs`, `DoctorsAvailable`). Los dashboards usan las métricas reales.

---

## 3. Objetivos de la observabilidad

1. **Detectar** un SEV-1 en menos de 2 minutos (MTTD), antes de que lo reporten los pacientes.
2. **Diagnosticar** la causa (BD, latencia, CPU, cola de mensajes) en un solo dashboard, para bajar el MTTR a menos de 15 minutos.
3. **Notificar** automáticamente al soporte por correo (Amazon SNS), sin depender de que alguien mire una pantalla.
4. **Traducir** la salud técnica a impacto clínico (pacientes no registrados, médicos disponibles, tiempo de espera) para la gerencia.
5. **Cuantificar** en dólares la pérdida en tiempo real y el gasto en nube, con etiquetas para asignar costos (FinOps).
6. **Trazar** cada transacción de punta a punta con logs JSON (`transaction_id`, `client_id`, `endpoint`, `status_code`, `latency_ms`).

---

## 4. Desarrollo de la solución

### 4.0 Arquitectura propuesta

![Arquitectura (draw.io)](docs/escena_eft_clinica.png)

Fuente editable: [`docs/escena_eft_clinica.drawio`](docs/escena_eft_clinica.drawio). Detalle del flujo:

```mermaid
flowchart LR
    LG[Generador de carga<br/>5 usuarios virtuales] -->|POST auth/process/confirm| API[API Admisión y Triaje<br/>Flask :5000<br/>systemd]
    API -->|/metrics cada 5 s| PROM[(Prometheus :9090<br/>reglas de alerta<br/>retención 15 d / 2 GB)]
    NE[node_exporter :9100<br/>CPU, RAM, disco] -->|cada 15 s| PROM
    PROM --> GRAF[Grafana :3000<br/>1 Infraestructura<br/>2 Negocio<br/>3 Costos y Pérdidas]
    API -->|transactions.log JSON| CWA[CloudWatch Agent]
    CWA -->|logs| CWL[(CloudWatch Logs<br/>/eft/clinica/transactions)]
    CWA -->|CPU/RAM/disco| CWM[(CloudWatch Metrics)]
    CWL -->|5 metric filters| CWM
    API -->|put_metric_data FinOps| CWM
    CWM --> ALM{5 alarmas}
    ALM -->|ALARM / OK| SNS[Amazon SNS] --> MAIL[Correo soporte]
    CWM --> CWD[Dashboard CloudWatch<br/>centralizado]
    CWM -->|datasource CloudWatch<br/>rol LabRole| GRAF
```

**¿Por qué híbrida?**
- **Prometheus + Grafana (open source, costo de licencia 0):** resolución de 5 segundos, PromQL para correlacionar, dashboards ricos. Es donde trabaja el ingeniero.
- **CloudWatch + SNS (servicio administrado):** si la EC2 o Prometheus caen, las alarmas siguen funcionando porque viven en AWS. Además centraliza logs y costos.
- **Una sola EC2 t2.small** para el stack open source: suficiente para el volumen del caso (ver costos en 4.4).

### 4.1 Métricas de infraestructura (exporters + PromQL)

**Configuración** ([`prometheus/prometheus.yml`](prometheus/prometheus.yml), comentado línea por línea):

| Job | Target | Intervalo | Justificación |
|---|---|---|---|
| `api_clinica_triaje` | `localhost:5000/metrics` | **5 s** | Servicio crítico: detectar en segundos |
| `node_exporter_ec2` | `localhost:9100` | 15 s | CPU real del EC2 (síntoma del post-mortem) |
| `prometheus` | `localhost:9090` | 15 s | Vigilar al vigilante |

Rotación de datos: `--storage.tsdb.retention.time=15d` y `--storage.tsdb.retention.size=2GB` ([`infraestructura/docker-compose.yml`](infraestructura/docker-compose.yml)).

**Consultas PromQL para aislar fallas** ([`prometheus/consultas_promql.txt`](prometheus/consultas_promql.txt)):

| # | Qué aísla | Consulta (resumen) | Evidencia |
|---|---|---|---|
| 1 | Paso del flujo que falla | `100 * sum by (endpoint)(rate(http_requests_total{status_code=~"5.."}[1m])) / sum by (endpoint)(rate(http_requests_total[1m]))` | ![](evidencias/promql/consulta_1.png) |
| 2 | Degradación previa a la caída | `histogram_quantile(0.95, sum by (le, endpoint)(rate(http_request_duration_seconds_bucket[2m])))` | ![](evidencias/promql/consulta_2.png) |
| 3 | Causa raíz: pool de BD | `max_over_time(db_connection_pool_active[1m])` | ![](evidencias/promql/consulta_3.png) |
| 4 | Efecto cascada en mensajería | `deriv(kafka_consumer_group_lag[2m])` | ![](evidencias/promql/consulta_4.png) |
| 5 | CPU real del host | `100 - avg by (instance)(rate(node_cpu_seconds_total{mode="idle"}[1m])) * 100` | ![](evidencias/promql/consulta_5.png) |

Optimización aplicada: agregar con `sum by` **antes** de dividir, usar *recording rules* (`clinica:http_5xx_ratio:rate1m`, `clinica:latencia_p95_segundos:rate2m`) para que dashboards y alertas no recalculen lo mismo, y `max_over_time` para no perder picos entre scrapes.

### 4.2 Instrumentación y logs

- La API ya está instrumentada con `prometheus_client`: contadores HTTP, histograma de latencia, contador de transacciones de negocio (`business_transactions_total{tx_type="triage_paciente"}`), gauges de KPI clínicos, pool de BD, lag de Kafka, hilos activos y estado de salud (`api_system_state`).
- El rubro se activa con `POST /seed_finops {"sector":"2"}`, que además carga el historial de costos de los últimos 13 días, hora a hora, en CloudWatch (`EFT/FinOpsLab/Billing`).
- Cada transacción escribe una línea JSON en `transactions.log`. El **CloudWatch Agent** ([`cloudwatch/amazon-cloudwatch-agent.json`](cloudwatch/amazon-cloudwatch-agent.json), explicado en [`cloudwatch/README_agente.md`](cloudwatch/README_agente.md)) la envía al log group `/eft/clinica/transactions` con retención de 30 días.
- **Metric filters** (métricas personalizadas desde logs, [`cloudwatch/setup_cloudwatch.sh`](cloudwatch/setup_cloudwatch.sh)):

| Métrica (`EFT/Clinica`) | Patrón | Uso |
|---|---|---|
| `ErroresCriticos` | `{ ($.status_code = 503) \|\| ($.message = "CRITICAL: Deadlock detected") }` | Solo existe en el SEV-1 → alarma principal |
| `Errores5xx` | `{ $.status_code >= 500 }` | Numerador de la tasa de error |
| `TotalPeticiones` | `{ $.latency_ms >= 0 }` | Denominador de la tasa de error |
| `TriajesExitosos` | `{ $.status_code = 200 }` | KPI de negocio en CloudWatch |
| `LatenciaMs` | valor `$.latency_ms` | Latencia real por transacción |

**Trazabilidad:** con Logs Insights se sigue un `transaction_id` o un `client_id` de punta a punta; el dashboard de CloudWatch incluye la tabla de los últimos errores con su código, endpoint, mensaje, latencia, `client_id` y `transaction_id` (el `stacktrace` completo queda en el log y se consulta con Logs Insights).

### 4.3 Alarmas y notificaciones

**Umbrales** (fundamentados en el SLO del post-mortem y en la línea base medida):

| Señal | Normal | Warning | Critical | Fundamento |
|---|---|---|---|---|
| Estado de salud | healthy | degraded | **down 30 s** | Mismo criterio de la app (error ≥ 50 % o latencia ≥ 3 s) |
| Tasa 5xx | ~20 % | > 35 % (1 min) | **> 50 % (30 s)** | Sobre la línea base crónica para evitar fatiga |
| Latencia p95 | < 0,6 s | > 0,8 s (1 min) | **> 3 s (30 s)** | SLO p95 < 0,8 s |
| Pool BD | 5-20 % | — | **> 80 % (30 s)** | Antesala de timeouts y deadlocks |
| Lag Kafka | 0-5 | > 100 y creciendo | — | Consumidores no dan abasto |
| CPU host | — | > 85 % (3 min) | — | Síntoma del post-mortem |
| Burn rate error budget | — | > 14,4x (5 min) | — | Agota el budget mensual en ~2 días (SRE Workbook) |

- **Prometheus** evalúa 10 alertas y 4 *recording rules* ([`prometheus/alert_rules.yml`](prometheus/alert_rules.yml)); se ven en la tabla "Alertas Prometheus activas" del dashboard de Infraestructura.
- **CloudWatch** tiene 5 alarmas, todas conectadas al tópico SNS `eft-clinica-alertas-soporte` (correo en ALARM **y** en OK):

| Alarma | Métrica | Condición |
|---|---|---|
| `Clinica-SEV1-ErroresCriticosBD` | `ErroresCriticos` (Sum, 1 min) | ≥ 5 en 1 de 1 periodos |
| `Clinica-LatenciaPromedio-Critica` | `LatenciaMs` (Average, 1 min) | > 3.000 ms en 2 de 2 |
| `Clinica-TasaError5xx-Critica` | metric math `100*Errores5xx/TotalPeticiones` | > 50 % en 2 de 2 |
| `Clinica-CPU-Host-Alta` | `cpu_usage_active` (CWAgent) | > 85 % en 3 de 3 |
| `FinOps-CloudWatchDev-CostoAnomalo` | `HourlyEstimatedCharge` Dev/CloudWatch | > 1 USD/h |

**¿Por qué no alertar por "cantidad de errores"?** En la prueba local del simulador, la operación normal generó ~45 errores 5xx por minuto (de ~209 peticiones) y el SEV-1 generó ~46 por minuto (de solo ~46 peticiones, porque cada una tarda 3-8 s). Un umbral por conteo **no distingue** la caída de un día normal. Por eso se alerta por **errores exclusivos del incidente** (`ErroresCriticos`: 0 en normal, ~45/min en la caída) y por **tasa porcentual** (20 % → 100 %).

Evidencias: ![Correo de alerta](evidencias/alarmas_sns/alerta_correo.png)
![Alarmas en estado ALARM](evidencias/alarmas_sns/alarmas_cloudwatch.png)

### 4.4 Estrategia FinOps

**a) Etiquetado (taxonomía aplicada a EC2, EBS, SNS, log group y alarmas):**

| Tag | Valor | Para qué |
|---|---|---|
| `Proyecto` | EFT-ADY1103 | Agrupar todo el gasto del proyecto |
| `Rubro` | Clinica | Separar por línea de negocio |
| `Servicio` | Admision-Triaje | Costo por servicio de negocio |
| `Environment` | Production | Separar producción de desarrollo |
| `CentroCosto` | TI-Clinica-Observabilidad | Imputación contable (showback/chargeback) |
| `Owner` | FRiquelme | Responsable del recurso |
| `Componente` | Observabilidad | Distinguir el costo de monitorear del costo de operar |

![Tags](evidencias/finops/tags_recursos.png)

**Presupuesto:** `setup_cloudwatch.sh` intenta crear un presupuesto de AWS Budgets de 30 USD/mes filtrado por `Proyecto=EFT-ADY1103`, que avisa por SNS al proyectar el 80 %. En AWS Academy Learner Lab el servicio Budgets está bloqueado, por eso el control de gasto se implementó con la alarma de costo `FinOps-CloudWatchDev-CostoAnomalo` y el dashboard de costos; en una cuenta real el presupuesto se crea con el mismo script.

**b) Hallazgo en los datos de facturación:** el panel "Anomalía de costo" muestra que **entre el 6 y el 7 de diciembre** el costo de **CloudWatch en Development (us-east-1)** saltó a un máximo de **8,74 USD/h**, cerca de 15 veces su nivel normal (0,10-0,60 USD/h) y muy por sobre el umbral de la alarma FinOps (1 USD/h). Es el patrón típico de logs en nivel DEBUG o métricas de alta cardinalidad olvidadas en un ambiente de pruebas. Acción: alarma `FinOps-CloudWatchDev-CostoAnomalo`, retención de logs obligatoria en Development y revisión semanal del dashboard de costos.

![Anomalía](evidencias/finops/anomalia_cloudwatch_dev.png)

**c) Proyección del costo de la plataforma de observabilidad** (us-east-1, on-demand, **sin** descontar capa gratuita):

| Ítem | Cálculo | USD/mes |
|---|---|---|
| EC2 t2.small (Prometheus, Grafana, node_exporter) | 730 h × 0,023 | 16,79 |
| EBS gp3 20 GB | 20 × 0,08 | 1,60 |
| Métricas personalizadas CloudWatch | 8 (5 de logs + 3 del agente) × 0,30 | 2,40 |
| Ingesta de logs | 10 GB × 0,50 (medido 2,4 GB/mes en el simulador; se usa ~4x como holgura para peaks reales) | 5,00 |
| Almacenamiento de logs (30 días) | 10 GB × 0,03 | 0,30 |
| Alarmas | 6 métricas evaluadas × 0,10 | 0,60 |
| Dashboard CloudWatch | 1 × 3,00 (las 3 primeras son gratis) | 3,00 |
| Consultas Logs Insights | ~10 GB escaneados × 0,005 | 0,05 |
| SNS correo, Prometheus, Grafana | Capa gratuita / open source | 0,00 |
| **Total** | | **29,74 USD/mes ≈ 357 USD/año** |

**d) Costo-beneficio frente al post-mortem:**

| Indicador | Valor |
|---|---|
| Pérdida del incidente | 54.150 USD |
| Costo anual de la observabilidad | 357 USD (**0,66 %** de la pérdida de un solo incidente) |
| Punto de equilibrio | evitar **1,9 segundos** de caída al mes (29,74 / 950 USD por minuto) |
| Escenario con la solución | Alarma en ≤ 2 min (MTTD medido: 68-107 s) + diagnóstico guiado → caída de 15 min en vez de 57 |
| Pérdida evitada por incidente | (57 − 15) × 950 = **39.900 USD** |
| Retorno anual con un solo incidente evitado | (39.900 − 357) / 357 ≈ **110 veces** la inversión |

Además del ahorro directo, la detección temprana reduce el riesgo regulatorio (multas por incumplir tiempos de atención) y el riesgo clínico, que no tiene precio en esta tabla.

### 4.5 Dashboards y evidencias dinámicas

Los tres dashboards se crean solos al iniciar Grafana (*provisioning*, [`grafana/`](grafana/)). Todos cumplen: ≥ 3 paneles con distintos tipos de visualización, títulos claros, ejes con unidad y **semaforización** según SLO/SLA.

| Dashboard | Audiencia y lenguaje | Paneles principales | Semáforo |
|---|---|---|---|
| **1. Infraestructura (SRE)** | Técnico | Estado (stat), pool BD y CPU (gauge), hilos (stat), latencia p95/p50 y 5xx por endpoint (series), req/s por código (barras), lag Kafka, tabla de alertas | 0,8 s / 3 s · 35 % / 50 % · 60 % / 80 % · 70 % / 85 % |
| **2. Negocio (Admisión de pacientes)** | Ejecutivo | "¿Está funcionando la admisión?" (stat), éxito de triaje vs. SLO 99,85 % (gauge), pacientes registrados vs. rechazados (barras), médicos disponibles (gauge), espera vs. SLA 30 min (serie), paso con más fallas (bar gauge) | Rojo < 50 %, amarillo < 99,85 %, verde ≥ 99,85 % |
| **3. Costos y Pérdidas (FinOps)** | Ejecutivo/financiero | Pérdida estimada y minutos de caída (stat), ritmo de pérdida USD/min (serie), costo AWS por servicio y por ambiente/región (CloudWatch), anomalía de costo, tabla costo-beneficio | Pérdida > 0 amarillo, > 9.500 USD (10 min) rojo |

**Infraestructura**
![Dashboard Infraestructura](evidencias/dashboards_dinamicos/infraestructura.gif)

**Negocio**
![Dashboard Negocio](evidencias/dashboards_dinamicos/negocio.gif)

**Costos y Pérdidas**
![Dashboard Costos](evidencias/dashboards_dinamicos/costos_finops.gif)

**Dashboard unificado de CloudWatch** (logs + métricas + alarmas + costos)
![CloudWatch](evidencias/cloudwatch/dashboard_centralizado.png)

### 4.6 Resultados de la prueba en AWS (14-12-2026)

Se ejecutaron 4 incidentes SEV-1 controlados sobre la EC2 `eft-clinica-observabilidad` (t2.small, us-east-1).

| Medición | Antes (post-mortem) | Con la solución |
|---|---|---|
| Detección del incidente (MTTD) | No detectado por el equipo (57 min de caída) | Alarma `Clinica-SEV1-ErroresCriticosBD` en **ALARM entre 68 segundos y 1 min 47 s** después de activar cada incidente (ej.: 11:19:30 → 11:20:38; 11:25:30 → 11:26:38) |
| Notificación al soporte | Ninguna | Correo SNS automático en ALARM y en OK |
| Confirmación por latencia y tasa de error | — | `Clinica-TasaError5xx-Critica` y `Clinica-LatenciaPromedio-Critica` en ALARM a los ~2-3 minutos (requieren 2 de 2 periodos) |
| Vuelta a la normalidad | Sin visibilidad | Las 3 alarmas vuelven a OK solas tras la recuperación |
| Diagnóstico de causa | Auditoría posterior | Pool de BD al 100 % y mensajes `Database connection timeout` / `Deadlock detected` visibles en el mismo minuto |

![Alarmas en ALARM durante el incidente](evidencias/alarmas_sns/alarmas_cloudwatch.png)

**Dashboard de CloudWatch, parte FinOps** (errores por tipo de mensaje, costo por servicio, anomalía y gasto por ambiente):
![CloudWatch FinOps](evidencias/cloudwatch/dashboard_centralizado_finops.png)

**Metric filters configurados:**
![Metric filters](evidencias/cloudwatch/metric_filters.png)

---

## 5. Conclusiones

1. **El incidente no fue solo una falla técnica, fue una falla de visibilidad.** La base de datos se saturó, pero lo que convirtió el problema en 57 minutos y 54.150 USD de pérdida fue que nadie lo vio. Con esta plataforma la misma saturación disparó la alarma SEV-1 en menos de 2 minutos en todas las pruebas (mejor caso: 68 segundos), porque los errores `Database connection timeout` y `Deadlock` solo aparecen durante una falla real.
2. **El modelo detecta el problema antes de que sea una caída.** La latencia p95 y el pool de conexiones suben antes que la tasa de error; las alertas *warning* sobre esas señales dan minutos de ventaja para actuar.
3. **La observabilidad reveló problemas que nadie buscaba:** ~20 % de errores crónicos en operación normal (el sistema nunca cumplió su SLO) y una anomalía de gasto en el ambiente de desarrollo. Ambos son acciones concretas de mejora.
4. **La inversión es marginal frente al riesgo:** 357 USD al año equivalen a menos de 1 % de la pérdida de un solo incidente, y se pagan con evitar 2 segundos de caída al mes.
5. **Próximos pasos recomendados:** corregir los errores 500/501 crónicos, agregar *health checks* y autoescalado para la capa de base de datos, definir guardias (*on-call*) con *runbooks* asociados a cada alarma, y revisar el dashboard de costos en el comité mensual.

---

## Anexo A · Estructura del repositorio

```text
eft-observabilidad-clinica/
├── README.md                          ← este informe
├── app/                               ← simulador del docente (sin modificar)
│   ├── app.py
│   ├── load_generator.py
│   └── requirements.txt
├── infraestructura/
│   ├── docker-compose.yml             ← Prometheus + Grafana + node_exporter
│   ├── user-data.sh                   ← arranque de la EC2
│   ├── deploy.sh                      ← despliegue completo
│   └── systemd/                       ← servicios de la API y del generador
├── prometheus/
│   ├── prometheus.yml
│   ├── alert_rules.yml
│   └── consultas_promql.txt
├── grafana/
│   ├── provisioning/                  ← datasources Prometheus + CloudWatch
│   └── dashboards/                    ← 01 infraestructura · 02 negocio · 03 costos
├── cloudwatch/
│   ├── amazon-cloudwatch-agent.json
│   ├── README_agente.md
│   ├── setup_cloudwatch.sh            ← SNS, metric filters, alarmas, dashboard
│   └── dashboard_cloudwatch.json
├── docs/
│   ├── despliegue.md                  ← guía paso a paso
│   └── escena_eft_clinica.drawio/.png ← diagrama de arquitectura (draw.io)
├── presentacion/EFT_Observabilidad_Clinica.pptx ← defensa oral
└── evidencias/
    ├── dashboards_dinamicos/          ← infraestructura.gif · negocio.gif · costos_finops.gif
    ├── alarmas_sns/                   ← alerta_correo.png · alarmas_cloudwatch.png
    ├── promql/                        ← consulta_1..5.png
    ├── cloudwatch/                    ← dashboard_centralizado(_finops).png · metric_filters.png
    └── finops/                        ← tags_recursos.png · anomalia_cloudwatch_dev.png
```
