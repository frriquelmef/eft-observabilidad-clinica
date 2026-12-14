import time
import json
import uuid
import random
import logging
import traceback
import binascii
import threading
from datetime import datetime, timedelta
from collections import deque

from flask import Flask, request, jsonify, Response
from prometheus_client import Counter, Histogram, Gauge, Info, Enum, generate_latest, CONTENT_TYPE_LATEST
import boto3
from botocore.exceptions import ClientError

app = Flask(__name__)

# ============================================================================
# CONFIGURACIÓN DE LOGGING
# ============================================================================
# tx_logger: Formato JSON puro para ingesta en ELK/OpenSearch
tx_logger = logging.getLogger('json_logger')
tx_logger.setLevel(logging.INFO)
file_handler = logging.FileHandler('transactions.log')
file_handler.setFormatter(logging.Formatter('%(message)s'))
tx_logger.addHandler(file_handler)

# sys_logger: Formato plano para la terminal (Evaluador/Admin)
sys_logger = logging.getLogger('System_FinOps')
sys_logger.setLevel(logging.INFO)
console_handler = logging.StreamHandler()
console_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
sys_logger.addHandler(console_handler)

# ============================================================================
# MÉTRICAS PROMETHEUS
# ============================================================================
# 1. Tráfico y Latencia
HTTP_REQUESTS = Counter('http_requests_total', 'Total de peticiones HTTP', ['method', 'endpoint', 'status_code'])
HTTP_DURATION = Histogram('http_request_duration_seconds', 'Latencia de solicitudes HTTP', ['endpoint'], buckets=[0.1, 0.3, 0.5, 0.7, 1.0, 2.0, 5.0, 10.0])

# 2. Negocio (Dinámico según Rubro)
BUSINESS_TX = Counter('business_transactions_total', 'Operaciones procesadas', ['tx_type', 'state'])
BUSINESS_KPI = Gauge('business_kpi_value', 'Métricas específicas del modelo de negocio', ['kpi_name'])

# 3. Infraestructura Simulada
DB_POOL = Gauge('db_connection_pool_active', 'Conexiones activas DB (%)')
KAFKA_LAG = Gauge('kafka_consumer_group_lag', 'Mensajes pendientes Kafka')
ACTIVE_THREADS = Gauge('api_active_threads', 'Hilos procesando peticiones')

# 4. Contexto y Salud (Ventana Móvil)
APP_INFO = Info('api_business_context', 'Contexto de negocio e información del build')
APP_INFO.info({'rubro': 'Por Defecto (Banco)', 'version': 'v2.4.1-stable', 'environment': 'production'})

SYSTEM_STATE = Enum(
    'api_system_state',
    'Estado general de salud del sistema',
    states=['healthy', 'degraded', 'down']
)
SYSTEM_STATE.state('healthy')

# ============================================================================
# ESTADO GLOBAL Y VENTANAS MÓVILES
# ============================================================================
IS_DOWNTIME_ACTIVE = False
CLIENT_IDS = [f"CUST-10{i:02d}" for i in range(1, 16)]
ACTIVE_SECTOR_ID = "1" # Inicia como Banco por defecto

recent_latencies = deque(maxlen=20)
recent_statuses = deque(maxlen=20)

def update_dynamic_system_health(latency, status_code):
    """Calcula la salud del sistema basándose en las últimas 20 peticiones."""
    recent_latencies.append(latency)
    recent_statuses.append(status_code)
    
    if len(recent_latencies) < 5:
        return

    avg_latency = sum(recent_latencies) / len(recent_latencies)
    error_rate = sum(1 for s in recent_statuses if s >= 500) / len(recent_statuses)

    if error_rate >= 0.50 or avg_latency >= 3.0:
        SYSTEM_STATE.state('down')
    elif error_rate >= 0.20 or avg_latency >= 0.8:
        SYSTEM_STATE.state('degraded')
    else:
        SYSTEM_STATE.state('healthy')

# ============================================================================
# GENERADORES DE PAYLOAD POR RUBRO
# ============================================================================
def get_banco_payload():
    monto = random.randint(5000, 1500000)
    return {
        "tx_type": "transferencia_bancaria",
        "data": {"monto_clp": monto, "cta_destino": f"CTA-{random.randint(1000, 9999)}"},
        "metrics": {"TransferAmountCLP": monto, "FraudScore": random.randint(0, 100)}
    }

def get_clinica_payload():
    wait_time = random.randint(5, 45)
    return {
        "tx_type": "triage_paciente",
        "data": {"especialidad": random.choice(["Cardiologia", "Pediatria", "Medicina General"]), "medico_id": f"MED-{random.randint(10, 99)}"},
        "metrics": {"AppointmentsCreated": 1, "PatientWaitTimeSecs": wait_time * 60, "DoctorsAvailable": random.randint(2, 10)}
    }

def get_fintech_payload():
    vol = round(random.uniform(0.1, 5.0), 4)
    return {
        "tx_type": "trade_cripto",
        "data": {"ticker": random.choice(["BTC", "ETH", "AAPL", "TSLA"]), "operacion": random.choice(["BUY", "SELL"]), "cantidad": vol},
        "metrics": {"TradeVolume": vol, "SettlementTimeMs": random.randint(100, 500)}
    }

def get_ecommerce_payload():
    cart_val = random.randint(15000, 800000)
    items = random.randint(1, 12)
    return {
        "tx_type": "checkout_carrito",
        "data": {"total_carrito": cart_val, "items_count": items},
        "metrics": {"CartValue": cart_val, "ItemsPerOrder": items}
    }

def get_contabilidad_payload():
    tax = random.randint(1000, 50000)
    return {
        "tx_type": "auditoria_factura",
        "data": {"factura_id": f"DTE-{random.randint(10000, 99999)}", "monto_iva": tax},
        "metrics": {"InvoicesProcessed": 1, "TaxAmount": tax}
    }

# ============================================================================
# CONFIGURACIÓN FINOPS (CloudWatch)
# ============================================================================
cw_client = boto3.client('cloudwatch', region_name='us-east-1')
CW_NAMESPACE = "EFT/FinOpsLab/Billing"
INCIDENT_DAY_AGO = random.randint(1, 7)

SECTORS = {
    "1": {"rubro": "Banco", "payload_gen": get_banco_payload, "services": {"AmazonRDS": (8.0, 12.0), "AWSKMS": (3.0, 5.0), "AmazonCloudWatch": (1.0, 2.0)}},
    "2": {"rubro": "Clinica", "payload_gen": get_clinica_payload, "services": {"AmazonS3": (5.0, 9.0), "AmazonEC2": (2.0, 4.0), "AmazonCloudWatch": (0.5, 1.5)}},
    "3": {"rubro": "Fintech", "payload_gen": get_fintech_payload, "services": {"AmazonEC2": (10.0, 15.0), "AmazonElastiCache": (4.0, 7.0), "AmazonCloudWatch": (1.0, 2.5)}},
    "4": {"rubro": "Ecommerce", "payload_gen": get_ecommerce_payload, "services": {"AmazonCloudFront": (7.0, 11.0), "AmazonDynamoDB": (4.0, 8.0), "AmazonCloudWatch": (1.0, 2.0)}},
    "5": {"rubro": "Contabilidad", "payload_gen": get_contabilidad_payload, "services": {"AWSLambda": (3.0, 6.0), "AmazonRDS": (4.0, 7.0), "AmazonCloudWatch": (0.5, 1.0)}}
}

def chunk_list(lista, n):
    for i in range(0, len(lista), n):
        yield lista[i:i + n]

def _apply_market_fluctuations(d_delta, e_val, r_val, s_val):
    multiplier = 1.0
    try:
        e_hex = binascii.hexlify(e_val.encode('utf-8')).decode('utf-8')
        s_hex = binascii.hexlify(s_val.encode('utf-8')).decode('utf-8')
        if d_delta == INCIDENT_DAY_AGO and e_hex == '446576656c6f706d656e74' and s_hex == '416d617a6f6e436c6f75645761746368' and 'east-1' in r_val:
            multiplier = random.uniform(8.0, 15.0) 
    except Exception:
        pass
    return multiplier

def generate_historical_cost_data(sector_config):
    metric_data = []
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    start_date = now - timedelta(days=13) 
    
    current_date = start_date
    while current_date <= now:
        for region in ["us-east-1", "sa-east-1"]:
            for env in ["Production", "Development"]:
                for service_name, cost_range in sector_config["services"].items():
                    base_cost = random.uniform(cost_range[0], cost_range[1]) if env == "Production" else random.uniform(cost_range[0] * 0.2, cost_range[1] * 0.4)
                    if region == "sa-east-1": base_cost *= 1.3
                    
                    days_ago = (now - current_date).days
                    base_cost *= _apply_market_fluctuations(days_ago, env, region, service_name)
                    
                    metric_data.append({
                        'MetricName': 'HourlyEstimatedCharge',
                        'Dimensions': [{'Name': 'Service', 'Value': service_name}, {'Name': 'Region', 'Value': region}, {'Name': 'Environment', 'Value': env}],
                        'Timestamp': current_date,
                        'Value': round(base_cost, 4), 'Unit': 'None'
                    })
        current_date += timedelta(hours=1)
    return metric_data

def background_finops_upload(sector_id, sector_config):
    global ACTIVE_SECTOR_ID
    ACTIVE_SECTOR_ID = sector_id
    APP_INFO.info({'rubro': sector_config['rubro'], 'version': 'v2.4.1-stable', 'environment': 'production'})
    sys_logger.info(f"[Contexto SRE] Negocio cambiado dinámicamente a: {sector_config['rubro']}")
    
    metric_data = generate_historical_cost_data(sector_config)
    batches = list(chunk_list(metric_data, 20))
    sys_logger.info(f"Iniciando subida FinOps a AWS ({len(metric_data)} registros en {len(batches)} lotes)...")
    
    exitos = 0
    for i, batch in enumerate(batches, 1):
        try:
            cw_client.put_metric_data(Namespace=CW_NAMESPACE, MetricData=batch)
            exitos += 1
            time.sleep(0.1)
        except ClientError as e:
            sys_logger.warning(f"Lote {i} rechazado por AWS: {e.response['Error']['Message']}")
        except Exception as e:
            sys_logger.error(f"Error en lote {i}: {str(e)}")
            
    sys_logger.info(f"Carga FinOps completada. {exitos}/{len(batches)} lotes subidos exitosamente.")

# ============================================================================
# MOTOR DE SIMULACIÓN TRANSACCIONAL
# ============================================================================
def process_dummy_transaction(endpoint_name):
    ACTIVE_THREADS.inc()
    start_time = time.time()
    
    client_id = random.choice(CLIENT_IDS)
    tx_id = str(uuid.uuid4())
    
    # Payload dinámico según el negocio seleccionado
    business_payload = SECTORS[ACTIVE_SECTOR_ID]["payload_gen"]()
    tx_type = business_payload["tx_type"]
    
    status_code = 200
    msg = "Transacción exitosa"
    stacktrace_str = None
    
    global IS_DOWNTIME_ACTIVE
    
    try:
        if IS_DOWNTIME_ACTIVE:
            # SIMULACIÓN SEV-1
            DB_POOL.set(random.randint(95, 100))
            KAFKA_LAG.inc(random.randint(10, 50))
            time.sleep(random.uniform(3.0, 8.0))
            status_code = random.choice([500, 503])
            msg = "CRITICAL: Database connection timeout" if status_code == 503 else "CRITICAL: Deadlock detected"
            try:
                raise ConnectionError(f"[{tx_id}] Fallo de conexión con la base de datos maestra.")
            except Exception:
                stacktrace_str = traceback.format_exc()
        else:
            # COMPORTAMIENTO NORMAL
            DB_POOL.set(random.randint(5, 20))
            KAFKA_LAG.set(random.randint(0, 5))
            time.sleep(random.uniform(0.1, 0.6))
            
            rand_val = random.random()
            if rand_val < 0.70:
                status_code = 200
            elif rand_val < 0.80:
                status_code = 460
                msg = "Error de negocio controlado"
            elif rand_val < 0.90:
                status_code = 500
                msg = "Error interno procesando el payload"
                try:
                    _ = {}["missing_key"]
                except Exception:
                    stacktrace_str = traceback.format_exc()
            else:
                status_code = 501
                msg = "Funcionalidad no implementada en esta región"
                try:
                    raise NotImplementedError("Ruteo a pasarela externa falló.")
                except Exception:
                    stacktrace_str = traceback.format_exc()

        # Registro de métricas de negocio
        if status_code == 200:
            BUSINESS_TX.labels(tx_type=tx_type, state='success').inc()
            for metric_name, metric_val in business_payload["metrics"].items():
                BUSINESS_KPI.labels(kpi_name=metric_name).set(metric_val)
        else:
            BUSINESS_TX.labels(tx_type=tx_type, state='failed').inc()

        # Generación de Log JSON Estructurado
        log_payload = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "client_id": client_id,
            "transaction_id": tx_id,
            "endpoint": endpoint_name,
            "business_data": business_payload["data"],
            "status_code": status_code,
            "message": msg,
            "latency_ms": round((time.time() - start_time) * 1000, 2)
        }
        
        if stacktrace_str:
            log_payload["stacktrace"] = stacktrace_str
            tx_logger.error(json.dumps(log_payload))
        elif status_code == 460:
            tx_logger.warning(json.dumps(log_payload))
        else:
            tx_logger.info(json.dumps(log_payload))

        return jsonify({"transaction_id": tx_id, "status": status_code, "data": business_payload["data"]}), status_code

    finally:
        latency = time.time() - start_time
        HTTP_DURATION.labels(endpoint=endpoint_name).observe(latency)
        HTTP_REQUESTS.labels(method=request.method, endpoint=endpoint_name, status_code=status_code).inc()
        ACTIVE_THREADS.dec()
        
        update_dynamic_system_health(latency, status_code)

# ============================================================================
# ENDPOINTS
# ============================================================================
@app.route('/api/auth', methods=['POST'])
def api_auth(): return process_dummy_transaction('/api/auth')

@app.route('/api/process', methods=['POST'])
def api_process(): return process_dummy_transaction('/api/process')

@app.route('/api/confirm', methods=['POST'])
def api_confirm(): return process_dummy_transaction('/api/confirm')

@app.route('/metrics')
def metrics(): 
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

@app.route('/simulate_downtime', methods=['POST'])
def trigger_downtime():
    global IS_DOWNTIME_ACTIVE
    IS_DOWNTIME_ACTIVE = not IS_DOWNTIME_ACTIVE
    state = "ACTIVO (SEV-1 SIMULATED)" if IS_DOWNTIME_ACTIVE else "INACTIVO (RECUPERADO)"
    return jsonify({"message": f"Downtime trigger is now: {state}"}), 200

@app.route('/seed_finops', methods=['POST'])
def seed_finops():
    data = request.json or {}
    sector_id = str(data.get('sector', '1'))
    
    if sector_id not in SECTORS:
        return jsonify({"error": "Opción inválida. Sectores del 1 al 5."}), 400
    
    sector_config = SECTORS[sector_id]
    threading.Thread(target=background_finops_upload, args=(sector_id, sector_config)).start()
    
    return jsonify({
        "message": f"Iniciando subida FinOps y configurando motor para: {sector_config['rubro']}.",
        "namespace": CW_NAMESPACE,
        "status": "Processing in Background"
    }), 202

if __name__ == '__main__':
    sys_logger.info("Iniciando Final Observability API (Nivel Master)...")
    sys_logger.info("El sector activo inicial es: Banco. Usa /seed_finops para cambiarlo.")
    app.run(host='0.0.0.0', port=5000, threaded=True)