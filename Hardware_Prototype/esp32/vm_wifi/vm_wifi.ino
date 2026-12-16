// VMscatter ESP32-S3. Rotate four known payloads every packet. Starts idle.
// Based on the laboratory S3 Wi-Fi source. Keep headers and air time unchanged.
#include <WiFi.h>
#include "esp_wifi.h"
#include "esp_timer.h"
#include "soc/gpio_reg.h"
#include <Preferences.h>

static Preferences prefs;

static const char *SSID = "VMscatter_WiFi_probe";
static const int SYNC_PIN = 4;
static int MPDU = 1496;
static uint32_t int_us = 102400;
static int ch = 6;
static int pwr_q = 84;
static char ftype = 'B';
static char rname[4] = "G6";
static wifi_phy_rate_t rate = WIFI_PHY_RATE_6M;
static bool ht = false;
static bool dsss = false;                           // 802.11b rate: 802.11b supported-rates IE
static uint8_t packets[4][1500];
static uint8_t *frm=packets[0];
static bool vary=false;
static volatile uint32_t nq = 0, nqfail = 0, ndone = 0, nfail = 0;
static volatile uint32_t npulse = 0, w_sum = 0, w_max = 0, w_n = 0;
static volatile int64_t t_rise = 0;
static volatile bool running = false;
static esp_timer_handle_t tmr = nullptr;

static inline void syncHigh() { REG_WRITE(GPIO_OUT_W1TS_REG, 1UL << SYNC_PIN); }
static inline void syncLow() { REG_WRITE(GPIO_OUT_W1TC_REG, 1UL << SYNC_PIN); }

static uint32_t xs(uint32_t &s) { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return s; }

static bool parseRate(const String &r) {
  dsss = false;
  if (r == "B1") { rate = WIFI_PHY_RATE_1M_L; ht = false; dsss = true; }
  else if (r == "B2") { rate = WIFI_PHY_RATE_2M_L; ht = false; dsss = true; }
  else if (r == "G6") { rate = WIFI_PHY_RATE_6M; ht = false; }
  else if (r == "G12") { rate = WIFI_PHY_RATE_12M; ht = false; }
  else if (r == "G24") { rate = WIFI_PHY_RATE_24M; ht = false; }
  else if (r == "G9") { rate = WIFI_PHY_RATE_9M; ht = false; }
  else if (r == "G18") { rate = WIFI_PHY_RATE_18M; ht = false; }
  else if (r == "G36") { rate = WIFI_PHY_RATE_36M; ht = false; }
  else if (r == "G48") { rate = WIFI_PHY_RATE_48M; ht = false; }
  else if (r == "G54") { rate = WIFI_PHY_RATE_54M; ht = false; }
  else if (r == "N0") { rate = WIFI_PHY_RATE_MCS0_LGI; ht = true; }
  else return false;
  strncpy(rname, r.c_str(), sizeof(rname) - 1);
  return true;
}

static void build_one(unsigned index) {
  frm=packets[index];
  uint8_t mac[6];
  esp_wifi_get_mac(WIFI_IF_STA, mac);
  memset(frm, 0, 1500);
  int k = 0;
  frm[k++] = ftype == 'P' ? 0x50 : 0x80; frm[k++] = 0x00;   // management: beacon or probe response
  frm[k++] = 0x00; frm[k++] = 0x00;                 // duration
  memset(frm + k, 0xff, 6); k += 6;                 // DA broadcast
  memcpy(frm + k, mac, 6); k += 6;                  // SA
  memcpy(frm + k, mac, 6); k += 6;                  // BSSID
  frm[k++] = 0x00; frm[k++] = 0x00;                 // sequence control (fixed)
  k += 8;                                           // timestamp (fixed 0)
  frm[k++] = 0x64; frm[k++] = 0x00;                 // beacon interval 100 TU
  frm[k++] = 0x01; frm[k++] = 0x00;                 // capability: ESS, open
  int n = strlen(SSID);
  frm[k++] = 0; frm[k++] = n; memcpy(frm + k, SSID, n); k += n;
  const uint8_t rates[10] = {1, 8, 0x8c, 0x12, 0x98, 0x24, 0xb0, 0x48, 0x60, 0x6c};   // OFDM 6B 9 12B 18 24B 36 48 54
  const uint8_t rates_b[6] = {1, 4, 0x82, 0x84, 0x8b, 0x96};   // DSSS/CCK 1B 2B 5.5B 11B
  if (dsss) { memcpy(frm + k, rates_b, 6); k += 6; }
  else { memcpy(frm + k, rates, 10); k += 10; }
  frm[k++] = 3; frm[k++] = 1; frm[k++] = (uint8_t)ch;   // DS parameter set
  if (ftype == 'B') {
    const uint8_t tim[6] = {5, 4, 0, 1, 0, 0};
    memcpy(frm + k, tim, 6); k += 6;
  }
  if (ht) {
    frm[k++] = 45; frm[k++] = 26;                   // HT capabilities: 20 MHz, SM PS disabled, MCS 0-7
    frm[k++] = 0x0c; frm[k++] = 0x00; frm[k++] = 0x00;
    frm[k++] = 0xff; k += 15;                       // supported MCS set
    k += 2 + 4 + 1;                                 // extended caps, TxBF, ASEL
    frm[k++] = 61; frm[k++] = 22;                   // HT operation: primary channel, 20 MHz only
    frm[k++] = (uint8_t)ch; k += 21;
  }
  uint32_t s = 0x2545F491u ^ (index*0x9e3779b9u);
  while (k + 6 <= MPDU) {                          // a filler IE needs at least 6 bytes (header + OUI)
    int room = MPDU - k;
    int len = room - 2 > 255 ? 255 : room - 2;
    if (room - 2 - len > 0 && room - 2 - len < 6) len -= 6;
    frm[k++] = 221; frm[k++] = (uint8_t)len;          // vendor-specific IE filler, fixed bytes
    frm[k++] = 0x02; frm[k++] = 0x58; frm[k++] = 0x35; frm[k++] = 0x01;
    for (int i = 4; i < len; i++) frm[k++] = (uint8_t)xs(s);
  }
}

static void build() {for (int i=3; i>=0; i--) build_one(i);}
static void done_cb(const esp_80211_tx_info_t *ti) {
  syncLow();
  int64_t w = esp_timer_get_time() - t_rise;
  if (w > 0 && w < 1000000) {
    w_sum += (uint32_t)w; w_n++;
    if ((uint32_t)w > w_max) w_max = (uint32_t)w;
  }
  if (!ti) return;
  ndone++;
  if (ti->rate != rate) nfail++;
}

static void tick(void *) {
  if (!running) return;
  syncLow();
  t_rise = esp_timer_get_time();
  syncHigh();
  npulse++;
  if (esp_wifi_80211_tx(WIFI_IF_STA, packets[vary ? (nq & 3) : 0], MPDU, false) == ESP_OK) nq++;
  else { nqfail++; syncLow(); }
}

static void runStart() {
  if (running) return;
  nq = nqfail = ndone = nfail = 0;
  npulse = w_sum = w_max = w_n = 0;
  if (!tmr) {
    esp_timer_create_args_t a = {};
    a.callback = tick;
    a.name = "bcn";
    esp_timer_create(&a, &tmr);
  }
  running = true;
  esp_timer_start_periodic(tmr, int_us);
  Serial.printf("R,int_us=%lu,mpdu=%d,ch=%d,rate=%s\n", (unsigned long)int_us, MPDU, ch, rname);
}

static void runStop() {
  if (tmr) esp_timer_stop(tmr);
  running = false;
  delay(20);
  syncLow();
  Serial.printf("D,%lu,%lu,%lu,%lu\n", (unsigned long)nq, (unsigned long)nqfail, (unsigned long)ndone, (unsigned long)nfail);
}

static void setPwr(int q) {
  pwr_q = constrain(q, 8, 84);
  esp_wifi_set_max_tx_power((int8_t)pwr_q);
  int8_t r8 = 0;
  esp_wifi_get_max_tx_power(&r8);
  Serial.printf("P,%d,%d\n", pwr_q, (int)r8);
}

static esp_err_t radioUp() {
  esp_wifi_stop();
  esp_err_t r = esp_wifi_config_80211_tx_rate(WIFI_IF_STA, rate);
  esp_wifi_start();
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_channel(ch, WIFI_SECOND_CHAN_NONE);
  setPwr(pwr_q);
  return r;
}

void setup() {
  pinMode(SYNC_PIN, OUTPUT);
  digitalWrite(SYNC_PIN, LOW);
  Serial.begin(115200);
  delay(1500);
  WiFi.mode(WIFI_STA);
  esp_wifi_set_ps(WIFI_PS_NONE);
  prefs.begin("tsbcn", false);
  ftype = prefs.getChar("type", 'B') == 'P' ? 'P' : 'B';
  parseRate(prefs.getString("rate", "G6"));
  esp_err_t r = radioUp();
  esp_wifi_register_80211_tx_cb(done_cb);
  build();
  uint8_t c = 0;
  wifi_second_chan_t sc;
  esp_wifi_get_channel(&c, &sc);
  Serial.printf("I,s3_ofdm_beacon rate=%s rate_cfg=%d ch=%d mpdu=%d ssid=%s sync=GPIO%d\n", rname, (int)r, (int)c, MPDU,
                SSID, SYNC_PIN);
  // Wait for the host RUN command.
}

String line;
uint32_t last_s = 0;
void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c != '\n') { line += c; continue; }
    line.trim();
    if (line == "VARY" && !running) {vary=true; Serial.println("VARY,4");}
    else if (line.startsWith("RATE ")) {
      bool was = running; if (was) runStop();
      String rr = line.substring(5); rr.trim(); rr.toUpperCase();
      if (parseRate(rr)) { prefs.putString("rate", rr); esp_err_t r = radioUp(); build(); Serial.printf("Q,%s,%d\n", rname, (int)r); }
      else Serial.println("E,rate must be B1|B2|G6|G9|G12|G18|G24|G36|G48|G54|N0");
      if (was) runStart();
    }
    else if (line.startsWith("LEN ")) {
      bool was = running; if (was) runStop();
      MPDU = constrain(line.substring(4).toInt(), 73, 1496); build();
      if (was) runStart();
    }
    else if (line.startsWith("INT ")) {
      bool was = running; if (was) runStop();
      int_us = max(5000L, line.substring(4).toInt());
      if (was) runStart();
    }
    else if (line.startsWith("CH ")) {
      bool was = running; if (was) runStop();
      ch = line.substring(3).toInt();
      esp_wifi_set_channel(ch, WIFI_SECOND_CHAN_NONE);
      build();
      if (was) runStart();
    }
    else if (line.startsWith("PWR ")) setPwr(line.substring(4).toInt());
    else if (line.startsWith("TYPE ")) {
      bool was = running; if (was) runStop();
      ftype = line.charAt(5) == 'P' ? 'P' : 'B'; prefs.putChar("type", ftype); build();
      Serial.printf("T,%c\n", ftype);
      if (was) runStart();
    }
    else if (line == "RUN") runStart();
    else if (line == "STOP") runStop();
    else if (line == "FRM") { for (int i = 0; i < MPDU; i++) Serial.printf("%02x", frm[i]); Serial.print("\n"); }
    else if (line == "ST") Serial.printf("T,ssid=%s,ch=%d,rate=%s,mpdu=%d,int_us=%lu,pwr_q=%d,running=%d,type=%c\n", SSID, ch,
                                         rname, MPDU, (unsigned long)int_us, pwr_q, (int)running, ftype);
    line = "";
  }
  if (running && millis() - last_s >= 1000) {
    last_s = millis();
    uint32_t n = w_n;
    Serial.printf("S,%lu,%lu,%lu,%lu,%d\n", (unsigned long)nq, (unsigned long)nqfail, (unsigned long)ndone,
                  (unsigned long)nfail, (int)running);
    Serial.printf("Y,%lu,%lu,%lu\n", (unsigned long)npulse, (unsigned long)(n ? w_sum / n : 0), (unsigned long)w_max);
  }
}
