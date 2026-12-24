/**
 * @file    esp32_bridge.ino
 * @brief   ESP32 Wireless Wi-Fi + Bluetooth Bridge for the STM32 4-Servo Arm.
 *
 * Bridges wireless commands from the Python Beast Dashboard (or any phone/PC)
 * directly to the STM32 Nucleo's USART1 at 115200 8N1:
 *
 *   ESP32 GPIO17 (TX2)  --->  STM32 D2 (PA10 / USART1_RX)
 *   ESP32 GPIO16 (RX2)  <---  STM32 D8 (PA9  / USART1_TX)
 *   ESP32 GND           ----  STM32 GND
 *
 * Wireless interfaces active simultaneously:
 *   1. Wi-Fi TCP Stream Socket (Port 9000, TCP_NODELAY) -> used by Python Dashboard
 *      (choose "ESP32 Wi-Fi" in the dashboard, e.g. 192.168.4.1:9000 or servo-arm.local:9000)
 *   2. Wi-Fi HTTP REST + Quick Mobile Web Pad (Port 80):
 *      - GET  http://<ip>/            -> mobile control pad
 *      - GET  http://<ip>/status      -> JSON bridge status
 *      - POST http://<ip>/cmd?c=B90   -> send a single command & get STM32 reply
 *   3. Wi-Fi Access Point fallback ("SERVO-ARM-ESP32" / "servo1234" -> 192.168.4.1)
 *      always available, plus optional home Wi-Fi Station + mDNS ("servo-arm.local").
 *   4. Bluetooth Classic SPP ("SERVO-ARM-BT") on classic ESP32 boards -> pairs as a
 *      wireless COM port on Windows/Android!
 */

#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>

/* Set WIFI_STA_SSID to your router name to join existing Wi-Fi.
 * Leave empty ("") to use the built-in Access Point (192.168.4.1) immediately. */
static const char *WIFI_STA_SSID = "";
static const char *WIFI_STA_PASS = "";

/* Always-on SoftAP credentials (connect PC/Phone to this Wi-Fi -> 192.168.4.1) */
static const char *WIFI_AP_SSID  = "SERVO-ARM-ESP32";
static const char *WIFI_AP_PASS  = "servo1234";
static const char *MDNS_NAME     = "servo-arm";

/* UART2 pins wired to STM32 Nucleo USART1 (3.3V logic on both chips) */
static const int      STM32_RX_PIN = 16;   /* ESP32 RX2 <- STM32 D8 (PA9  TX) */
static const int      STM32_TX_PIN = 17;   /* ESP32 TX2 -> STM32 D2 (PA10 RX) */
static const uint32_t STM32_BAUD   = 115200;
static const uint16_t TCP_PORT     = 9000;

#ifndef LED_BUILTIN
#define LED_BUILTIN 2
#endif

/* Enable Bluetooth Classic SPP automatically on classic ESP32 targets */
#if defined(CONFIG_BT_ENABLED) && defined(CONFIG_BLUEDROID_ENABLED) && !defined(CONFIG_IDF_TARGET_ESP32S2) && !defined(CONFIG_IDF_TARGET_ESP32S3) && !defined(CONFIG_IDF_TARGET_ESP32C3)
#define USE_CLASSIC_BT 1
#include "BluetoothSerial.h"
BluetoothSerial SerialBT;
#else
#define USE_CLASSIC_BT 0
#endif

WiFiServer tcpServer(TCP_PORT);
WiFiClient tcpClient;
WebServer  httpServer(80);

static uint32_t g_tx_lines = 0;
static uint32_t g_rx_lines = 0;
static String   g_last_stm_reply = "";

/* Mini mobile web pad hosted directly on http://192.168.4.1/ */
static const char MINI_HTML[] PROGMEM = R"HTML(
<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32 -> STM32 Servo Bridge</title>
<style>
body{background:#0b0f19;color:#e6f1ff;font-family:system-ui,sans-serif;margin:0;padding:18px}
h2{margin:0 0 6px;color:#00e5ff}p{margin:4px 0 14px;color:#8fa3bf;font-size:14px}
.card{background:#131a2a;border:1px solid #22304d;border-radius:12px;padding:14px;margin-bottom:12px}
.row{display:flex;align-items:center;gap:10px;margin:10px 0}
label{width:80px;font-weight:600}input[type=range]{flex:1}
button{background:#1d2b44;color:#fff;border:1px solid #00e5ff;border-radius:8px;padding:9px 14px;font-weight:600;cursor:pointer}
button.stop{background:#5a1220;border-color:#ff3b5c}
#reply{font-family:monospace;color:#39ff88}
</style></head><body>
<h2>ESP32 Wireless Servo Bridge</h2>
<p>TCP stream port: <b>9000</b> &bull; Reply: <span id="reply">ready</span></p>
<div class="card">
  <div class="row"><label>Base</label><input type="range" min="0" max="180" value="90" oninput="s('B'+this.value)"></div>
  <div class="row"><label>Shoulder</label><input type="range" min="15" max="165" value="90" oninput="s('S'+this.value)"></div>
  <div class="row"><label>Elbow</label><input type="range" min="15" max="165" value="90" oninput="s('E'+this.value)"></div>
  <div class="row"><label>Claw</label><input type="range" min="0" max="180" value="180" oninput="s('G'+this.value)"></div>
</div>
<div class="card row" style="flex-wrap:wrap">
  <button onclick="s('H')">Home</button>
  <button onclick="s('C1')">Claw Open</button>
  <button onclick="s('C0')">Claw Close</button>
  <button onclick="s('D1')">Pick &amp; Place Demo</button>
  <button class="stop" onclick="s('STOP')">STOP</button>
</div>
<script>
let t=null;
function s(c){clearTimeout(t);t=setTimeout(()=>fetch('/cmd?c='+encodeURIComponent(c),{method:'POST'}).then(r=>r.text()).then(x=>document.getElementById('reply').textContent=c+' -> '+x.trim()),35);}
</script></body></html>
)HTML";

static void addCors()
{
    httpServer.sendHeader("Access-Control-Allow-Origin", "*");
    httpServer.sendHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
    httpServer.sendHeader("Access-Control-Allow-Headers", "Content-Type");
}

static String transactStm32(const String &cmd, uint32_t timeoutMs = 150)
{
    while (Serial2.available()) { Serial2.read(); }
    Serial2.print(cmd);
    Serial2.print('\n');
    g_tx_lines++;

    String out = "";
    uint32_t t0 = millis();
    while (millis() - t0 < timeoutMs) {
        while (Serial2.available()) {
            char ch = (char)Serial2.read();
            out += ch;
            if (out.endsWith("OK\r\n") || out.endsWith("ERR\r\n") ||
                out.endsWith("OK\n")   || out.endsWith("ERR\n")) {
                g_rx_lines++;
                g_last_stm_reply = out;
                g_last_stm_reply.trim();
                return out;
            }
        }
        delay(1);
    }
    return out.length() ? out : String("TIMEOUT\r\n");
}

void setup()
{
    pinMode(LED_BUILTIN, OUTPUT);
    digitalWrite(LED_BUILTIN, LOW);

    Serial.begin(115200);
    Serial2.setRxBufferSize(1024);
    Serial2.begin(STM32_BAUD, SERIAL_8N1, STM32_RX_PIN, STM32_TX_PIN);

    /* Configure Wi-Fi AP (and optional STA) */
    if (WIFI_STA_SSID[0] != '\0') {
        WiFi.mode(WIFI_AP_STA);
        WiFi.begin(WIFI_STA_SSID, WIFI_STA_PASS);
        Serial.printf("[ESP32] Connecting to Wi-Fi '%s'...\n", WIFI_STA_SSID);
        uint32_t t0 = millis();
        while (WiFi.status() != WL_CONNECTED && (millis() - t0) < 8000) {
            delay(250);
            Serial.print('.');
        }
        Serial.println();
    } else {
        WiFi.mode(WIFI_AP);
    }

    WiFi.softAP(WIFI_AP_SSID, WIFI_AP_PASS);
    WiFi.setSleep(false); /* Low-latency Wi-Fi for real-time servo streaming */

    if (MDNS.begin(MDNS_NAME)) {
        MDNS.addService("servo-arm", "tcp", TCP_PORT);
        MDNS.addService("http", "tcp", 80);
    }

#if USE_CLASSIC_BT
    SerialBT.begin("SERVO-ARM-BT");
    Serial.println("[ESP32] Bluetooth SPP ready: SERVO-ARM-BT");
#endif

    tcpServer.begin();
    tcpServer.setNoDelay(true);

    httpServer.on("/", HTTP_GET, []() {
        addCors();
        httpServer.send_P(200, "text/html", MINI_HTML);
    });
    httpServer.on("/status", HTTP_GET, []() {
        addCors();
        String json = "{\"ap_ip\":\"" + WiFi.softAPIP().toString() +
                      "\",\"sta_ip\":\"" + WiFi.localIP().toString() +
                      "\",\"tcp_port\":" + String(TCP_PORT) +
                      ",\"tx\":" + String(g_tx_lines) +
                      ",\"rx\":" + String(g_rx_lines) +
                      ",\"last\":\"" + g_last_stm_reply + "\"}";
        httpServer.send(200, "application/json", json);
    });
    httpServer.on("/cmd", HTTP_ANY, []() {
        addCors();
        if (httpServer.method() == HTTP_OPTIONS) {
            httpServer.send(204);
            return;
        }
        String cmd = httpServer.hasArg("c") ? httpServer.arg("c") : httpServer.arg("plain");
        cmd.trim();
        if (cmd.length() == 0) {
            httpServer.send(400, "text/plain", "ERR\r\n");
            return;
        }
        String rep = transactStm32(cmd);
        httpServer.send(200, "text/plain", rep);
    });
    httpServer.begin();

    Serial.println("\n=== ESP32 -> STM32 Wireless Servo Bridge Ready ===");
    Serial.printf("  AP Wi-Fi : %s (pass: %s) -> %s:%u\n",
                  WIFI_AP_SSID, WIFI_AP_PASS, WiFi.softAPIP().toString().c_str(), TCP_PORT);
    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("  STA IP   : %s:%u (mDNS: %s.local:%u)\n",
                      WiFi.localIP().toString().c_str(), TCP_PORT, MDNS_NAME, TCP_PORT);
    }
}

void loop()
{
    httpServer.handleClient();

    /* Accept newest TCP dashboard connection */
    if (tcpServer.hasClient()) {
        WiFiClient incoming = tcpServer.available();
        if (incoming) {
            if (tcpClient && tcpClient.connected()) {
                tcpClient.stop();
            }
            tcpClient = incoming;
            tcpClient.setNoDelay(true);
            digitalWrite(LED_BUILTIN, HIGH);
            Serial.println("[ESP32] Dashboard TCP client connected");
        }
    }
    if (tcpClient && !tcpClient.connected()) {
        digitalWrite(LED_BUILTIN, LOW);
    }

    /* Forward TCP -> STM32 UART2 */
    if (tcpClient && tcpClient.connected()) {
        uint8_t buf[128];
        int avail = tcpClient.available();
        if (avail > 0) {
            int n = tcpClient.read(buf, min(avail, (int)sizeof(buf)));
            if (n > 0) {
                Serial2.write(buf, n);
                for (int i = 0; i < n; i++) {
                    if (buf[i] == '\n') { g_tx_lines++; }
                }
            }
        }
    }

#if USE_CLASSIC_BT
    /* Forward Bluetooth SPP -> STM32 UART2 */
    while (SerialBT.available()) {
        uint8_t b = (uint8_t)SerialBT.read();
        Serial2.write(b);
        if (b == '\n') { g_tx_lines++; }
    }
#endif

    /* Forward STM32 UART2 replies -> TCP client & Bluetooth SPP */
    uint8_t rxBuf[128];
    int rxAvail = Serial2.available();
    if (rxAvail > 0) {
        int n = Serial2.readBytes(rxBuf, min(rxAvail, (int)sizeof(rxBuf)));
        if (n > 0) {
            if (tcpClient && tcpClient.connected()) {
                tcpClient.write(rxBuf, n);
            }
#if USE_CLASSIC_BT
            if (SerialBT.hasClient()) {
                SerialBT.write(rxBuf, n);
            }
#endif
            for (int i = 0; i < n; i++) {
                if (rxBuf[i] == '\n') { g_rx_lines++; }
            }
        }
    }
}
