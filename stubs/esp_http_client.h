// Host model of the esp_http_client calls used by the sketch. One perform() is one
// HTTPS exchange handled by the world model in sim.h.
#pragma once
#include <cstddef>
#include <string>
#include "sim.h"
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_HTTP_CONNECT 0x7002
enum esp_http_client_method_t { HTTP_METHOD_GET, HTTP_METHOD_POST, HTTP_METHOD_PUT };
enum esp_http_client_event_id_t { HTTP_EVENT_ERROR, HTTP_EVENT_ON_CONNECTED, HTTP_EVENT_ON_DATA, HTTP_EVENT_ON_FINISH };
struct esp_http_client_event_t { esp_http_client_event_id_t event_id; void *user_data; void *data; int data_len; };
typedef esp_err_t (*http_event_handle_cb)(esp_http_client_event_t *);
struct esp_http_client_config_t {
  const char *url; esp_http_client_method_t method; int (*crt_bundle_attach)(void *);
  bool disable_auto_redirect; int timeout_ms; int buffer_size_tx;
  http_event_handle_cb event_handler; void *user_data;
};
struct esp_http_client { esp_http_client_config_t cfg; std::string url, body, ctype; int status; };
typedef esp_http_client *esp_http_client_handle_t;
inline esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *c) {
  auto *h = new esp_http_client(); h->cfg = *c; h->url = c->url ? c->url : ""; h->status = -1; return h;
}
inline esp_err_t esp_http_client_set_header(esp_http_client_handle_t h, const char *k, const char *v) {
  if (std::string(k) == "Content-Type") { h->ctype = v; }
  return ESP_OK;
}
inline esp_err_t esp_http_client_set_post_field(esp_http_client_handle_t h, const char *d, int n) { h->body.assign(d, n); return ESP_OK; }
inline esp_err_t esp_http_client_perform(esp_http_client_handle_t h) {
  std::string resp;
  int st = sim::https((int)h->cfg.method, h->url, h->body, h->cfg.timeout_ms, h->cfg.buffer_size_tx, resp);
  if (st < 0) return ESP_ERR_HTTP_CONNECT;
  h->status = st;
  if (h->cfg.event_handler && !resp.empty()) {
    for (size_t off = 0; off < resp.size(); off += 512) {           // deliver in 512-byte chunks
      size_t n = resp.size() - off < 512 ? resp.size() - off : 512;
      esp_http_client_event_t ev{HTTP_EVENT_ON_DATA, h->cfg.user_data, (void *)(resp.data() + off), (int)n};
      h->cfg.event_handler(&ev);
    }
  }
  return ESP_OK;
}
inline int esp_http_client_get_status_code(esp_http_client_handle_t h) { return h->status; }
inline esp_err_t esp_http_client_cleanup(esp_http_client_handle_t h) { delete h; return ESP_OK; }
inline const char *esp_err_to_name(esp_err_t e) { return e == ESP_ERR_HTTP_CONNECT ? "ESP_ERR_HTTP_CONNECT" : "ESP_FAIL"; }
