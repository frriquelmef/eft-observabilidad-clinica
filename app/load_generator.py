import time
import random
import threading
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ============================================================================
# CONFIGURACIÓN DEL GENERADOR DE CARGA
# ============================================================================
BASE_URL = "http://localhost:5000"
VIRTUAL_USERS = 5  # Cantidad de hilos (usuarios) concurrentes
THINK_TIME_MIN = 0.2  # Segundos mínimos entre peticiones de un mismo usuario
THINK_TIME_MAX = 1.0  # Segundos máximos

# Contadores globales para la terminal
stats = {"success": 0, "errors": 0, "timeouts": 0}
stats_lock = threading.Lock()

# ============================================================================
# CONFIGURACIÓN DE SESIÓN (Connection Pooling y Retries)
# ============================================================================
def create_session():
    """
    Crea una sesión HTTP persistente. Esto es mucho más eficiente y realista 
    que hacer un curl aislado cada vez, ya que reutiliza conexiones TCP (Keep-Alive).
    """
    session = requests.Session()
    # No configuramos retries automáticos agresivos para que los errores 500/503 
    # lleguen rápido a nuestras métricas durante la simulación del SEV-1.
    adapter = HTTPAdapter(pool_connections=10, pool_maxsize=10)
    session.mount('http://', adapter)
    return session

# ============================================================================
# LÓGICA DEL USUARIO VIRTUAL
# ============================================================================
def virtual_user_journey(user_id):
    """
    Simula el comportamiento de un usuario completando un flujo transaccional.
    """
    session = create_session()
    print(f"[*] Usuario Virtual {user_id} iniciado y listo.")
    
    while True:
        try:
            # --- PASO 1: Autenticación ---
            res_auth = session.post(f"{BASE_URL}/api/auth", timeout=10)
            update_stats(res_auth.status_code)
            time.sleep(random.uniform(THINK_TIME_MIN, THINK_TIME_MAX))

            # --- PASO 2: Procesamiento ---
            res_process = session.post(f"{BASE_URL}/api/process", timeout=10)
            update_stats(res_process.status_code)
            time.sleep(random.uniform(THINK_TIME_MIN, THINK_TIME_MAX))

            # --- PASO 3: Confirmación ---
            res_confirm = session.post(f"{BASE_URL}/api/confirm", timeout=10)
            update_stats(res_confirm.status_code)
            
            # Pausa un poco más larga antes de iniciar una nueva transacción completa
            time.sleep(random.uniform(1.0, 3.0))

        except requests.exceptions.Timeout:
            # Ocurrirá cuando el SEV-1 esté activo y la latencia se dispare
            with stats_lock:
                stats["timeouts"] += 1
            print(f"[VU-{user_id}] ERROR: Timeout en la conexión (Posible degradación).")
            time.sleep(2) # Backoff tras error
            
        except requests.exceptions.ConnectionError:
            print(f"[VU-{user_id}] CRITICAL: No se pudo conectar a la API. ¿Está caída?")
            time.sleep(5) # Backoff largo si la API no responde

        except Exception as e:
            with stats_lock:
                stats["errors"] += 1
            print(f"[VU-{user_id}] Error inesperado: {e}")
            time.sleep(2)

def update_stats(status_code):
    """Actualiza los contadores globales basándose en el código HTTP."""
    with stats_lock:
        if 200 <= status_code < 300:
            stats["success"] += 1
        else:
            stats["errors"] += 1

# ============================================================================
# MONITOR DE ESTADO POR TERMINAL
# ============================================================================
def print_statistics():
    """Imprime un resumen de tráfico en la terminal cada 5 segundos."""
    while True:
        time.sleep(5)
        with stats_lock:
            print(f"--- [Métricas de Tráfico] --- Éxitos: {stats['success']} | Errores HTTP: {stats['errors']} | Timeouts: {stats['timeouts']} ---")

# ============================================================================
# EJECUCIÓN PRINCIPAL
# ============================================================================
if __name__ == "__main__":
    print("Iniciando Generador de Carga Inteligente...")
    print(f"Simulando {VIRTUAL_USERS} usuarios concurrentes ejecutando flujos completos.")
    print("Presiona Ctrl+C para detener.\n")

    # Iniciar hilo de monitorización en terminal
    monitor_thread = threading.Thread(target=print_statistics, daemon=True)
    monitor_thread.start()

    # Iniciar los hilos de los Usuarios Virtuales
    threads = []
    for i in range(1, VIRTUAL_USERS + 1):
        t = threading.Thread(target=virtual_user_journey, args=(i,), daemon=True)
        threads.append(t)
        t.start()
        # Escalonamos el inicio de los hilos para no crear un pico irreal al segundo 0 (Ramp-up)
        time.sleep(0.5) 

    # Mantener el hilo principal vivo
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nDeteniendo Generador de Carga. ¡Hasta luego!")