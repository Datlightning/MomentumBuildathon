#include <Arduino.h>
#include <WiFi.h>
#include <WebSocketsClient.h>

const char* WIFI_SSID = "SreesPhone";
const char* WIFI_PASS = "44Avonwood";
const char* SERVER_IP = "172.20.10.7";
const int SERVER_PORT = 8000;
const char* WS_PATH = "/ws/audio";

const int MIC_ANALOG = 34;
const int MIC_DIGITAL = 25;
const int LED_PIN = 2;

WebSocketsClient webSocket;
bool ws_connected = false;
bool recording = false;

void handleCommand(const String& message) {
    Serial.println("Command received: " + message);
    if (message == "START_RECORDING") {
        recording = true;
        digitalWrite(LED_PIN, HIGH);
        Serial.println("Recording enabled");
    } else if (message == "STOP_RECORDING") {
        recording = false;
        digitalWrite(LED_PIN, LOW);
        Serial.println("Recording disabled");
    }
}

void webSocketEvent(WStype_t type, uint8_t* payload, size_t length) {
    switch (type) {
        case WStype_DISCONNECTED:
            ws_connected = false;
            Serial.println("WebSocket disconnected");
            break;
        case WStype_CONNECTED:
            ws_connected = true;
            Serial.println("WebSocket connected");
            break;
        case WStype_TEXT: {
            String text = String((char*)payload, length);
            handleCommand(text);
            break;
        }
        default:
            break;
    }
}

void setup() {
    Serial.begin(115200);
    delay(2000);

    pinMode(MIC_DIGITAL, INPUT);
    pinMode(LED_PIN, OUTPUT);
    digitalWrite(LED_PIN, LOW);
    analogReadResolution(12);

    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    delay(500);

    Serial.println("\n--- Scanning for WiFi networks ---");
    int n = WiFi.scanNetworks();
    for (int i = 0; i < n; i++) {
        Serial.print(i);
        Serial.print(": ");
        Serial.print(WiFi.SSID(i));
        Serial.print(" (");
        Serial.print(WiFi.RSSI(i));
        Serial.println(" dBm)");
    }
    Serial.println("--- Scan complete ---\n");

    Serial.print("Trying to connect to: ");
    Serial.println(WIFI_SSID);

    WiFi.begin(WIFI_SSID, WIFI_PASS);
    Serial.print("Connecting");

    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\nConnected! IP: %s\n", WiFi.localIP().toString().c_str());
        webSocket.begin(SERVER_IP, SERVER_PORT, WS_PATH);
        webSocket.onEvent(webSocketEvent);
        webSocket.setReconnectInterval(3000);
    } else {
        Serial.printf("\nFailed to connect! Status: %d\n", WiFi.status());
        Serial.println("Restarting in 5 seconds...");
        delay(5000);
        ESP.restart();
    }
}

void loop() {
    webSocket.loop();

    static unsigned long lastSend = 0;
    unsigned long now = millis();
    unsigned long interval = recording ? 100 : 1000;
    if (now - lastSend >= interval) {
        int soundLevel = analogRead(MIC_ANALOG);
        int triggered = digitalRead(MIC_DIGITAL);
        String data = "{\"sound_level\":" + String(soundLevel) + ",\"triggered\":" + String(triggered) + ",\"recording\":" + String(recording ? 1 : 0) + "}";
        if (ws_connected) {
            webSocket.sendTXT(data);
            Serial.println("Sent: " + data);
        } else {
            Serial.println("Waiting for WebSocket connection...");
        }
        lastSend = now;
    }
}
