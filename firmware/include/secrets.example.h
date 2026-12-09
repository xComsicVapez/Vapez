#pragma once

// Copy to secrets.h and fill in. secrets.h is gitignored.

static const char *WIFI_SSID = "your-ssid";
static const char *WIFI_PASS = "your-password";

// Optional basic auth for /stream and /capture (leave empty to disable)
static const char *STREAM_USER = "";
static const char *STREAM_PASS = "";

// mDNS name → http://invisible-cam.local
static const char *MDNS_HOSTNAME = "invisible-cam";
