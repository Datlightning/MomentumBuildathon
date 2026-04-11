#include <Arduino.h>
#include <WiFi.h>
#include <WebSocketsClient.h>

const char* WIFI_SSID = "SreesPhone";
const char* WIFI_PASS = "44Avonwood";
const char* SERVER_IP = "172.20.10.7";
const int SERVER_PORT = 8000;

const int MIC_ANALOG = 34;
const int MIC_DIGITAL = 25;

WebSocketsClient webSocket;

void webSocketEvent(WStype_t type, uint8_t* payload, size_t length) {
    switch (type) {
        case WStype_DISCONNECTED:
            Serial.println("WebSocket disconnected");
            break;
        case WStype_CONNECTED:
            Serial.println("WebSocket connected");
            break;
    }
}

void setup() {
    Serial.begin(115200);
    delay(2000);

    pinMode(MIC_DIGITAL, INPUT);
    analogReadResolution(12);

    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    delay(500);

    // Scan for networks first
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
        Serial.println("\nConnected! IP: " + WiFi.localIP().toString());
        webSocket.begin(SERVER_IP, SERVER_PORT, "/ws/audio");
        webSocket.onEvent(webSocketEvent);
        webSocket.setReconnectInterval(3000);
    } else {
        Serial.println("\nFailed to connect! Status: " + String(WiFi.status()));
        Serial.println("Restarting in 5 seconds...");
        delay(5000);
        ESP.restart();
    }
}

void loop() {
    webSocket.loop();

    int soundLevel = analogRead(MIC_ANALOG);
    int triggered = digitalRead(MIC_DIGITAL);

    String data = String(soundLevel) + "," + String(triggered);
    webSocket.sendTXT(data);

    Serial.println("Sent: " + data);
    delay(100);
}