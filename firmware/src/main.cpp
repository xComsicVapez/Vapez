/**
 * Invisible Cam — OV3660 MJPEG server for the custom ESP32-S3 PCB.
 * Flash over USB-C with PlatformIO / Arduino IDE like any ESP32-S3.
 * microSD (SPI) for local snapshots / clip dumps.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <SPI.h>
#include <SD.h>
#include <esp_camera.h>

#include "camera_pins.h"
#include "sd_pins.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#warning "Missing include/secrets.h — copy secrets.example.h"
static const char *WIFI_SSID = "changeme";
static const char *WIFI_PASS = "changeme";
static const char *STREAM_USER = "";
static const char *STREAM_PASS = "";
static const char *MDNS_HOSTNAME = "invisible-cam";
#endif

#ifndef CAM_PROFILE
#define CAM_PROFILE "stream"
#endif

WebServer server(80);
static bool sdReady = false;
static uint32_t sdSaveIndex = 0;

static framesize_t profileFrameSize() {
  if (strcmp(CAM_PROFILE, "detail") == 0) return FRAMESIZE_UXGA;
  if (strcmp(CAM_PROFILE, "smooth") == 0) return FRAMESIZE_HD;
  return FRAMESIZE_SXGA;
}

static int profileJpegQuality() {
  if (strcmp(CAM_PROFILE, "detail") == 0) return 10;
  if (strcmp(CAM_PROFILE, "smooth") == 0) return 14;
  return 12;
}

static bool initCamera() {
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = profileFrameSize();
  config.jpeg_quality = profileJpegQuality();
  config.fb_count = 2;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x\n", err);
    return false;
  }

  sensor_t *s = esp_camera_sensor_get();
  if (!s) return false;

  Serial.printf("Sensor PID: 0x%02x\n", s->id.PID);
  if (s->id.PID == 0x3660) {
    s->set_vflip(s, 1);
    s->set_hmirror(s, 0);
    s->set_brightness(s, 0);
    s->set_saturation(s, 0);
    s->set_whitebal(s, 1);
    s->set_awb_gain(s, 1);
    s->set_exposure_ctrl(s, 1);
    s->set_gain_ctrl(s, 1);
    s->set_lenc(s, 1);
  }

  return true;
}

static bool initSd() {
  pinMode(SD_CD_GPIO, INPUT_PULLUP);
  if (digitalRead(SD_CD_GPIO) == HIGH) {
    Serial.println("SD: no card (CD high)");
    return false;
  }

  SPI.begin(SD_SCK_GPIO, SD_MISO_GPIO, SD_MOSI_GPIO, SD_CS_GPIO);
  if (!SD.begin(SD_CS_GPIO, SPI, 20000000)) {
    Serial.println("SD: mount failed");
    return false;
  }

  uint8_t cardType = SD.cardType();
  if (cardType == CARD_NONE) {
    Serial.println("SD: card type none");
    return false;
  }

  Serial.printf("SD: OK type=%u size=%llu MB\n", cardType,
                SD.cardSize() / (1024ULL * 1024ULL));

  if (!SD.exists("/clips")) {
    SD.mkdir("/clips");
  }
  return true;
}

static bool authed() {
  if (STREAM_USER[0] == '\0') return true;
  return server.authenticate(STREAM_USER, STREAM_PASS);
}

static void handleRoot() {
  String html = F(
      "<!doctype html><html><head><meta charset=utf-8>"
      "<meta name=viewport content=\"width=device-width,initial-scale=1\">"
      "<title>Invisible Cam</title>"
      "<style>"
      "body{margin:0;background:#0f1115;color:#e8eef7;font:15px/1.4 system-ui,sans-serif}"
      "main{max-width:960px;margin:0 auto;padding:1.25rem}"
      "h1{font-size:1.25rem;font-weight:600;margin:0 0 .5rem}"
      "p{color:#8b9bb4;margin:0 0 1rem}"
      "img{width:100%;background:#000;border:1px solid #243044}"
      "a{color:#7dd3a7;margin-right:1rem}"
      "</style></head><body><main>"
      "<h1>Invisible Cam</h1>"
      "<p>OV3660 · ESP32-S3 · profile ");
  html += CAM_PROFILE;
  html += sdReady ? " · SD ready" : " · SD empty/missing";
  html += F("</p><p>"
            "<a href=/capture>snapshot</a>"
            "<a href=/sd/save>save to SD</a>"
            "<a href=/sd/list>list SD</a>"
            "<a href=/status>status</a>"
            "</p><img src=/stream alt=stream>"
            "</main></body></html>");
  server.send(200, "text/html", html);
}

static void handleCapture() {
  if (!authed()) return server.requestAuthentication();
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    server.send(503, "text/plain", "capture failed");
    return;
  }
  server.sendHeader("Content-Disposition", "inline; filename=capture.jpg");
  server.send_P(200, "image/jpeg", (const char *)fb->buf, fb->len);
  esp_camera_fb_return(fb);
}

static void handleStream() {
  if (!authed()) return server.requestAuthentication();

  WiFiClient client = server.client();
  String response = F(
      "HTTP/1.1 200 OK\r\n"
      "Content-Type: multipart/x-mixed-replace; boundary=frame\r\n"
      "Access-Control-Allow-Origin: *\r\n"
      "Cache-Control: no-store\r\n"
      "Connection: close\r\n\r\n");
  client.print(response);

  while (client.connected()) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
      delay(10);
      continue;
    }
    client.printf(
        "--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n",
        fb->len);
    client.write(fb->buf, fb->len);
    client.print("\r\n");
    esp_camera_fb_return(fb);
    delay(1);
  }
}

static bool writeFrameToSd(camera_fb_t *fb, String *outPath) {
  if (!sdReady || !fb) return false;
  char path[48];
  snprintf(path, sizeof(path), "/clips/IMG_%05lu.jpg",
           (unsigned long)(sdSaveIndex++));
  File f = SD.open(path, FILE_WRITE);
  if (!f) return false;
  size_t written = f.write(fb->buf, fb->len);
  f.close();
  if (outPath) *outPath = path;
  return written == fb->len;
}

static void handleSdSave() {
  if (!authed()) return server.requestAuthentication();
  if (!sdReady) {
    server.send(503, "text/plain", "SD not mounted");
    return;
  }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    server.send(503, "text/plain", "capture failed");
    return;
  }
  String path;
  bool ok = writeFrameToSd(fb, &path);
  esp_camera_fb_return(fb);
  if (!ok) {
    server.send(500, "text/plain", "SD write failed");
    return;
  }
  server.send(200, "application/json",
              String("{\"ok\":true,\"path\":\"") + path + "\"}");
}

static void handleSdList() {
  if (!authed()) return server.requestAuthentication();
  if (!sdReady) {
    server.send(503, "text/plain", "SD not mounted");
    return;
  }
  File dir = SD.open("/clips");
  if (!dir || !dir.isDirectory()) {
    server.send(200, "application/json", "{\"files\":[]}");
    return;
  }
  String json = "{\"files\":[";
  bool first = true;
  File entry = dir.openNextFile();
  while (entry) {
    if (!entry.isDirectory()) {
      if (!first) json += ",";
      first = false;
      json += "{\"name\":\"";
      json += entry.name();
      json += "\",\"size\":";
      json += String((uint32_t)entry.size());
      json += "}";
    }
    entry.close();
    entry = dir.openNextFile();
  }
  dir.close();
  json += "]}";
  server.send(200, "application/json", json);
}

static void handleStatus() {
  sensor_t *s = esp_camera_sensor_get();
  String json = "{";
  json += "\"ip\":\"" + WiFi.localIP().toString() + "\",";
  json += "\"rssi\":" + String(WiFi.RSSI()) + ",";
  json += "\"profile\":\"" + String(CAM_PROFILE) + "\",";
  json += "\"pid\":\"0x" + String(s ? s->id.PID : 0, HEX) + "\",";
  json += "\"heap\":" + String(ESP.getFreeHeap()) + ",";
  json += "\"psram\":" + String(ESP.getFreePsram()) + ",";
  json += "\"sd\":" + String(sdReady ? "true" : "false");
  if (sdReady) {
    json += ",\"sd_mb\":" + String((uint32_t)(SD.cardSize() / (1024ULL * 1024ULL)));
    json += ",\"sd_used_mb\":" +
            String((uint32_t)(SD.usedBytes() / (1024ULL * 1024ULL)));
  }
  json += "}";
  server.send(200, "application/json", json);
}

static void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("WiFi: connecting to %s", WIFI_SSID);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 30000) {
    delay(400);
    Serial.print('.');
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WiFi OK %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.println("WiFi failed — check secrets.h");
  }
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\nInvisible Cam boot");

  if (!initCamera()) {
    Serial.println("Halting: camera");
    while (true) delay(1000);
  }

  sdReady = initSd();

  connectWifi();

  if (MDNS.begin(MDNS_HOSTNAME)) {
    MDNS.addService("http", "tcp", 80);
    Serial.printf("mDNS http://%s.local\n", MDNS_HOSTNAME);
  }

  server.on("/", HTTP_GET, handleRoot);
  server.on("/stream", HTTP_GET, handleStream);
  server.on("/capture", HTTP_GET, handleCapture);
  server.on("/sd/save", HTTP_GET, handleSdSave);
  server.on("/sd/list", HTTP_GET, handleSdList);
  server.on("/status", HTTP_GET, handleStatus);
  server.begin();
  Serial.println("HTTP server on :80");
}

void loop() {
  server.handleClient();
}
