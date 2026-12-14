# Configuración del CloudWatch Agent (explicación línea por línea)

El JSON no admite comentarios, por eso la explicación va en este archivo.

| Bloque / clave | Valor | Por qué |
|---|---|---|
| `agent.metrics_collection_interval` | 60 | Resolución estándar (1 min). Resolución de 1 s cuesta más y no aporta para CPU/RAM. |
| `agent.region` | us-east-1 | Misma región donde `app.py` publica las métricas FinOps. Todo queda centralizado. |
| `agent.run_as_user` | root | Necesario para leer `/home/ubuntu/...` sin cambiar permisos. |
| `metrics.namespace` | `EFT/Clinica/Host` | Namespace propio: separa nuestras métricas de las de AWS y facilita el costeo. |
| `metrics.append_dimensions.InstanceId` | `${aws:InstanceId}` | Cada métrica queda asociada a la EC2 que la emitió (trazabilidad). |
| `cpu.cpu_usage_active` | total | Responde al síntoma del post-mortem: CPU al 100 % sin alerta. |
| `mem.mem_used_percent` | — | La métrica de RAM **no** existe en EC2 sin agente; es la gran razón para instalarlo. |
| `disk.used_percent` en `/` | cada 300 s | Evita que Prometheus/logs llenen el disco. 5 min basta: el disco cambia lento. |
| `logs...file_path` | `app/transactions.log` | Log JSON estructurado que genera la API (una línea = una transacción). |
| `log_group_name` | `/eft/clinica/transactions` | Grupo donde se crean los **metric filters** (métricas personalizadas desde logs). |
| `log_stream_name` | `{instance_id}-api-triaje` | Un stream por instancia: si se escala horizontalmente, cada nodo es identificable. |
| `retention_in_days` | 30 | FinOps: sin retención los logs se guardan para siempre y se pagan para siempre. |

Total de métricas personalizadas del agente: 3 (CPU, RAM, disco) → 0,90 USD/mes.
