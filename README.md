# Invernadero Automático IoT con ESP32


Sistema que mide las condiciones de un cultivo, riega de forma automática cuando el suelo está seco y se controla a distancia desde Telegram.

- **Autor:** Omar de Jesus Navarro Elizondo
- **Video de sustentación:** (https://drive.google.com/file/d/1HIOYDQoceITwqbq1HOL6OXCj7sWNZZi5/view?usp=sharing)
- **Simulación en Wokwi:** (https://wokwi.com/projects/482730888266890241)
- **Propuesta del proyecto:** [docs/Propuesta Proyecto Final IoT.pdf](docs/)

## ¿Qué hace?

1. Mide la **humedad del suelo**, la **temperatura** y la **humedad del aire**.
2. Activa una **bomba de agua** (mediante un relé) cuando la humedad del suelo baja de 30 % y la apaga al llegar a 50 %.
3. Envía **alertas a Telegram**: riego automático, temperatura alta (más de 35 °C) y paro por tiempo máximo.
4. Se controla desde el chat del bot con los comandos `/on`, `/off`, `/auto` y `/estado`. Solo obedece al dueño del bot.
5. **Seguridad:** la bomba nunca trabaja más de 30 s seguidos y espera unos segundos entre riegos automáticos.

## Esquema de conexión

![Esquema de conexión](docs/esquema-conexion.png)

## Hardware

| Componente | Función | Pin ESP32 |
|---|---|---|
| ESP32 DevKit v1 | Microcontrolador con WiFi | n/a |
| Sensor DHT22 | Temperatura y humedad del aire (entrada) | GPIO 15 |
| Sensor de humedad de suelo | Entrada analógica (ADC) | GPIO 34 |
| Módulo relé de 1 canal 5 V | Conmuta la bomba (salida) | GPIO 26 |
| Bomba de agua 3-6 V | Actuador de riego | Por COM/NO del relé |

> **Nota sobre el simulador:** la práctica se realizó en Wokwi por indicación del profesor. Como Wokwi no tiene sensor de humedad de suelo, se simula con un **potenciómetro**, y la bomba se representa con un **LED con resistencia de 220 Ω** conectado al relé. El DHT22 sustituye al DHT11 porque es el que simula Wokwi.

### Conexiones

| Origen | Destino |
|---|---|
| DHT22 VCC / SDA / GND | 3V3 / GPIO 15 / GND |
| Potenciómetro VCC / SIG / GND | 3V3 / GPIO 34 / GND |
| Relé VCC / GND / IN | 5V / GND / GPIO 26 |
| Relé COM | 5V |
| Relé NO | Resistencia 220 Ω → LED (ánodo); cátodo → GND |

El circuito completo está en `diagram.json` (se puede pegar en Wokwi).

## Estructura del repositorio

| Archivo | Contenido |
|---|---|
| `main.py` | Programa principal, documentado |
| `diagram.json` | Circuito para el simulador Wokwi |
| `claves_ejemplo.py` | Plantilla de credenciales de Telegram |
| `.gitignore` | Evita subir `claves.py` |
| `docs/` | Propuesta en PDF y capturas |

## Cómo ejecutarlo en Wokwi

1. Crea un proyecto **ESP32 → MicroPython** en [wokwi.com](https://wokwi.com).
2. Pega `diagram.json` en su pestaña.
3. Pega `main.py`.
4. Crea un archivo `claves.py` (copia de `claves_ejemplo.py`) con tu token y Chat ID.
5. Presiona **Play**.
6. Mueve el potenciómetro hacia el lado "seco" para activar el riego automático.

## Bot de Telegram

1. En **@BotFather** crea el bot con `/newbot` y copia el token.
2. Abre tu bot y presiona **Iniciar** (obligatorio).
3. Con **@myidbot** obtén tu Chat ID con `/getid`.
4. Escribe ambos datos en `claves.py`.

| Comando | Efecto |
|---|---|
| `/on` | Enciende la bomba (se corta sola a los 30 s) |
| `/off` | Apaga la bomba |
| `/auto` | Vuelve al control automático por humedad de suelo |
| `/estado` | Responde con suelo, temperatura, humedad del aire y estado de la bomba |

## Pruebas realizadas

| Prueba | Cómo se hizo | Resultado esperado |
|---|---|---|
| Riego automático | Bajar el potenciómetro por debajo de 30 % | Se activa el relé y el LED, llega alerta a Telegram |
| Apagado automático | Subir el potenciómetro a 50 % o más | La bomba se apaga |
| Alerta de temperatura | Subir el DHT22 a más de 35 °C | Llega alerta a Telegram |
| Control remoto | Enviar `/on`, `/off`, `/auto` y `/estado` al bot | La bomba responde y el bot confirma |
| Paro de seguridad | Mantener la bomba encendida 30 s | Se apaga sola y avisa por Telegram |

## Calibración del sensor de suelo real

En `main.py` ajusta `SECO` y `MOJADO` con las lecturas de tu sensor (al aire y sumergido en agua). Un sensor capacitivo da valores altos cuando está seco.

## Seguridad

- Solo corriente continua de bajo voltaje (5 V). Nunca se conecta voltaje de pared.
- El token de Telegram vive en `claves.py`, que **no** se sube al repositorio. Si se expone, se revoca con `/revoke` en @BotFather.
- El ESP32 solo atiende comandos del Chat ID configurado.

## Presupuesto estimado

Aproximadamente **$735 MXN** (detalle en la propuesta).