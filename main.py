"""
INVERNADERO AUTOMATICO IoT - ESP32 + MicroPython
=================================================

Que hace este programa:
  1. Mide la humedad del suelo, la temperatura y la humedad del aire.
  2. Riega solo cuando el suelo esta seco (bomba controlada con un rele).
  3. Publica los datos en formato JSON por MQTT cada 10 segundos.
  4. Recibe comandos remotos por MQTT: ON, OFF o AUTO.
  5. Envia alertas a Telegram (temperatura alta y riego automatico).

Entradas (sensores):
  - Humedad de suelo -> GPIO 34 (ADC). En Wokwi se simula con un potenciometro.
  - DHT22 (temperatura y humedad del aire) -> GPIO 15.
Salida (actuador):
  - Modulo rele -> GPIO 26. El rele conmuta la bomba de agua
    (en Wokwi la bomba se representa con un LED).
Red:
  - WiFi + MQTT (broker publico HiveMQ) + API de Telegram.

Archivos necesarios en la placa:
  - main.py          (este archivo)
  - umqttsimple.py   (cliente MQTT)
  - claves.py        (TOKEN y CHAT_ID de Telegram, opcional; NO se sube a GitHub)
"""

import network
import time
import json
import dht
import ubinascii
import machine
from machine import Pin, ADC
from umqttsimple import MQTTClient

# Segun la version de MicroPython, el modulo se llama requests o urequests
try:
    import requests
except ImportError:
    import urequests as requests

# Credenciales de Telegram guardadas aparte para no publicarlas en GitHub.
# Si el archivo claves.py no existe, el programa funciona sin alertas.
try:
    from claves import TOKEN, CHAT_ID
except ImportError:
    TOKEN = None
    CHAT_ID = None

# =====================================================================
# CONFIGURACION
# =====================================================================

# --- Pines ---
PIN_DHT = 15      # Sensor DHT22 (datos)
PIN_SUELO = 34    # Sensor de humedad de suelo (entrada analogica ADC1)
PIN_RELE = 26     # Modulo rele (senal IN)

# --- WiFi (red virtual de Wokwi) ---
WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""

# --- MQTT ---
MQTT_SERVER = "broker.hivemq.com"
MQTT_PORT = 1883
# Cambia esto por algo unico tuyo: el broker es publico y lo usa mas gente
ID_PROYECTO = "tunombre"
TOPIC_TELEMETRIA = ("invernadero/%s/telemetria" % ID_PROYECTO).encode()
TOPIC_COMANDO = ("invernadero/%s/bomba" % ID_PROYECTO).encode()
CLIENT_ID = b"esp32_inv_" + ubinascii.hexlify(machine.unique_id())

# --- Calibracion del sensor de suelo (valores del ADC, 0 a 4095) ---
# Con el potenciometro de Wokwi: SECO = 4095 y MOJADO = 0.
# Con un sensor capacitivo real, mide tu sensor al aire/seco y en agua
# y escribe aqui esos dos valores (el sensor da numeros ALTOS en seco).
SECO = 4095
MOJADO = 0

# --- Logica de riego ---
UMBRAL_ENCENDER = 30      # Si la humedad del suelo baja de 30 %, riega
UMBRAL_APAGAR = 50        # Deja de regar al llegar a 50 %
MAX_RIEGO_S = 30          # Seguridad: tiempo maximo continuo de la bomba (s)
ESPERA_RIEGO_S = 60       # Espera minima entre riegos automaticos (s)
RELE_ACTIVO_EN_ALTO = True  # Cambia a False si tu rele se activa con nivel bajo

# --- Alertas ---
TEMP_ALERTA = 35.0        # Alerta a Telegram si la temperatura supera este valor (C)

# --- Tiempos del bucle principal (milisegundos) ---
INTERVALO_LECTURA_MS = 2000       # El DHT22 necesita minimo 2 s entre lecturas
INTERVALO_PUBLICACION_MS = 10000  # Telemetria cada 10 s
INTERVALO_PING_MS = 30000         # Mantiene viva la conexion MQTT

# =====================================================================
# HARDWARE
# =====================================================================

rele = Pin(PIN_RELE, Pin.OUT)
rele.value(0 if RELE_ACTIVO_EN_ALTO else 1)   # Bomba apagada al arrancar

sensor_aire = dht.DHT22(Pin(PIN_DHT))         # Con un DHT11 fisico: dht.DHT11

suelo_adc = ADC(Pin(PIN_SUELO))
suelo_adc.atten(ADC.ATTN_11DB)                # Permite leer hasta ~3.3 V

# =====================================================================
# ESTADO DEL SISTEMA
# =====================================================================

temp = 0.0              # Temperatura del aire (C)
hum = 0.0               # Humedad del aire (%)
suelo_pct = 0           # Humedad del suelo (%)
modo = "AUTO"           # AUTO, MANUAL_ON o MANUAL_OFF
bomba_on = False        # Estado actual de la bomba
t_inicio_riego = 0      # Instante en que arranco la bomba
t_fin_riego = None      # Instante en que se detuvo por ultima vez
alerta_temp_activa = False   # Evita repetir la alerta de temperatura

# =====================================================================
# FUNCIONES
# =====================================================================


def codificar(texto):
    """Codifica el texto para usarlo en una URL (espacios, simbolos, etc.)."""
    resultado = ""
    for byte in texto.encode("utf-8"):
        c = chr(byte)
        if (c.isalpha() and byte < 128) or c.isdigit() or c in "-_.~":
            resultado += c
        else:
            resultado += "%{:02X}".format(byte)
    return resultado


def enviar_telegram(mensaje):
    """Envia un mensaje al chat de Telegram. Devuelve True si se entrego."""
    if TOKEN is None or CHAT_ID is None:
        print("(Telegram sin configurar) ->", mensaje)
        return False
    url = "https://api.telegram.org/bot{}/sendMessage?chat_id={}&text={}".format(
        TOKEN, CHAT_ID, codificar(mensaje))
    try:
        r = requests.get(url)
        codigo = r.status_code
        r.close()
        print("Telegram:", codigo)
        return codigo == 200
    except Exception as e:
        print("Error al enviar a Telegram:", e)
        return False


def set_bomba(estado):
    """Enciende (True) o apaga (False) la bomba mediante el rele."""
    global bomba_on, t_inicio_riego, t_fin_riego
    if estado == bomba_on:
        return
    bomba_on = estado
    rele.value(1 if estado == RELE_ACTIVO_EN_ALTO else 0)
    if estado:
        t_inicio_riego = time.ticks_ms()
        print(">>> BOMBA ENCENDIDA")
    else:
        t_fin_riego = time.ticks_ms()
        print(">>> BOMBA APAGADA")


def al_recibir(topic, msg):
    """Callback MQTT: se ejecuta al llegar un comando (ON, OFF o AUTO)."""
    global modo
    comando = msg.strip().upper()
    print("Comando recibido:", comando)
    if comando == b"ON":
        modo = "MANUAL_ON"
    elif comando == b"OFF":
        modo = "MANUAL_OFF"
    elif comando == b"AUTO":
        modo = "AUTO"
    else:
        print("Comando desconocido (usa ON, OFF o AUTO)")


def conectar_mqtt():
    """Conecta al broker, registra el callback y se suscribe al topic de comandos."""
    c = MQTTClient(CLIENT_ID, MQTT_SERVER, port=MQTT_PORT, keepalive=60)
    c.set_callback(al_recibir)     # Debe registrarse ANTES de subscribe()
    c.connect()
    c.subscribe(TOPIC_COMANDO)
    print("MQTT conectado a", MQTT_SERVER)
    print("Comandos en:", TOPIC_COMANDO.decode())
    return c


def leer_sensores():
    """Actualiza la humedad del suelo, la temperatura y la humedad del aire."""
    global temp, hum, suelo_pct
    # Humedad de suelo: convierte la lectura cruda del ADC a porcentaje
    crudo = suelo_adc.read()
    pct = (SECO - crudo) * 100 // (SECO - MOJADO)
    suelo_pct = max(0, min(100, pct))
    # Temperatura y humedad del aire (si falla, conserva el ultimo valor)
    try:
        sensor_aire.measure()
        temp = sensor_aire.temperature()
        hum = sensor_aire.humidity()
    except OSError:
        print("Error al leer el DHT22, se conserva el ultimo valor")


def controlar_bomba(ahora):
    """Decide si la bomba debe estar encendida segun el modo y el suelo."""
    global modo

    # Seguridad: ninguna bomba funciona mas de MAX_RIEGO_S seguidos
    if bomba_on and time.ticks_diff(ahora, t_inicio_riego) >= MAX_RIEGO_S * 1000:
        set_bomba(False)
        modo = "AUTO"
        print("Riego detenido por tiempo maximo")
        enviar_telegram("Riego detenido por tiempo maximo. Revisa el deposito de agua.")
        return

    if modo == "MANUAL_ON":
        set_bomba(True)
    elif modo == "MANUAL_OFF":
        set_bomba(False)
    else:  # AUTO
        if bomba_on:
            if suelo_pct >= UMBRAL_APAGAR:
                set_bomba(False)
        else:
            espera_ok = (t_fin_riego is None or
                         time.ticks_diff(ahora, t_fin_riego) // 1000 >= ESPERA_RIEGO_S)
            if suelo_pct <= UMBRAL_ENCENDER and espera_ok:
                set_bomba(True)
                enviar_telegram("Riego automatico iniciado. Humedad de suelo: %d%%" % suelo_pct)


def revisar_temperatura():
    """Envia una alerta a Telegram si la temperatura supera el limite."""
    global alerta_temp_activa
    if temp > TEMP_ALERTA and not alerta_temp_activa:
        alerta_temp_activa = True
        enviar_telegram("ALERTA: temperatura alta en el invernadero: %.1f C" % temp)
    elif temp < TEMP_ALERTA - 2:
        alerta_temp_activa = False   # Se rearma al bajar 2 grados del limite


def publicar_telemetria(cliente):
    """Publica el estado completo en formato JSON."""
    payload = json.dumps({
        "suelo": suelo_pct,
        "temp": temp,
        "hum": hum,
        "bomba": 1 if bomba_on else 0,
        "modo": modo,
    })
    cliente.publish(TOPIC_TELEMETRIA, payload)
    print("Publicado:", payload)


# =====================================================================
# PROGRAMA PRINCIPAL
# =====================================================================

# 1. Conexion WiFi
print("Conectando a la red WiFi", end="")
sta_if = network.WLAN(network.STA_IF)
sta_if.active(True)
sta_if.connect(WIFI_SSID, WIFI_PASSWORD)
while not sta_if.isconnected():
    print(".", end="")
    time.sleep(0.5)
print("\nWiFi conectado. IP:", sta_if.ifconfig()[0])

# 2. Conexion MQTT
cliente = conectar_mqtt()
enviar_telegram("Invernadero en linea.")

# 3. Bucle principal (sin bloqueos largos para atender los comandos rapido)
ahora = time.ticks_ms()
t_lectura = time.ticks_add(ahora, -INTERVALO_LECTURA_MS)         # Lee de inmediato
t_publicacion = time.ticks_add(ahora, -INTERVALO_PUBLICACION_MS)  # Publica de inmediato
t_ping = ahora

while True:
    ahora = time.ticks_ms()
    try:
        cliente.check_msg()     # Atiende comandos MQTT (ejecuta el callback)

        if time.ticks_diff(ahora, t_lectura) >= INTERVALO_LECTURA_MS:
            t_lectura = ahora
            leer_sensores()
            controlar_bomba(ahora)
            revisar_temperatura()
            print("Suelo: %d%% | Temp: %.1f C | Aire: %.1f%% | Bomba: %s | Modo: %s" % (
                suelo_pct, temp, hum, "ON" if bomba_on else "OFF", modo))

        if time.ticks_diff(ahora, t_publicacion) >= INTERVALO_PUBLICACION_MS:
            t_publicacion = ahora
            publicar_telemetria(cliente)

        if time.ticks_diff(ahora, t_ping) >= INTERVALO_PING_MS:
            t_ping = ahora
            cliente.ping()

    except OSError as e:
        print("Conexion MQTT perdida:", e, "- reconectando...")
        time.sleep(2)
        try:
            cliente = conectar_mqtt()
        except OSError:
            print("No se pudo reconectar, se reintenta")

    time.sleep_ms(100)
