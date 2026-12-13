// twinpin.h - Arduino side of twinpin. Mirrors twinpin/spec.py.
// Copied next to every generated sketch by `twinpin build`.
#pragma once
#include <Arduino.h>
#include <math.h>

#ifdef TWINPIN_USE_SERVO
#  if defined(ARDUINO_ARCH_ESP32)
#    include <ESP32Servo.h>
#  else
#    include <Servo.h>
#  endif
#endif

#ifdef TWINPIN_USE_WIRE
#  include <Wire.h>
#endif

#define TWINPIN_LEN(a) ((long)(sizeof(a) / sizeof((a)[0])))

namespace twinpin {

// ---------------------------------------------------------------- helpers

inline long randint(long a, long b) { return random(a, b + 1); }
inline float random01() { return random(0, 1000000L) / 1000000.0f; }
inline float uniform(float a, float b) { return a + (b - a) * random01(); }

// float -> text the way Python prints it (0.5, not 0.50)
inline String fstr(float v) {
  if (isnan(v)) return String("nan");
  if (isinf(v)) return String(v > 0 ? "inf" : "-inf");
  float a = fabs(v);
  int int_digits = 1;
  while (a >= 10.0f && int_digits < 10) { a /= 10.0f; int_digits++; }
  int decimals = 7 - int_digits;
  if (decimals < 1) decimals = 1;
  String s(v, decimals);
  int dot = s.indexOf('.');
  if (dot >= 0) {
    unsigned int end = s.length();
    while (end > (unsigned int)dot + 2 && s[end - 1] == '0') end--;
    s = s.substring(0, end);
  }
  return s;
}

// Python semantics for //, %, **, abs, min, max, round
inline long floordiv(long a, long b) {
  long q = a / b;
  if ((a % b != 0) && ((a < 0) != (b < 0))) q--;
  return q;
}
inline float floordiv(float a, float b) { return (float)floor(a / b); }

inline long mod(long a, long b) {
  long r = a % b;
  if (r != 0 && ((r < 0) != (b < 0))) r += b;
  return r;
}
inline float mod(float a, float b) {
  float r = (float)fmod(a, b);
  if (r != 0 && ((r < 0) != (b < 0))) r += b;
  return r;
}

inline long ipow(long base, long exp) {
  if (exp < 0) return 0;
  long r = 1;
  while (exp-- > 0) r *= base;
  return r;
}

inline long py_abs(long x) { return x < 0 ? -x : x; }
inline float py_abs(float x) { return x < 0 ? -x : x; }
inline long py_min(long a, long b) { return a < b ? a : b; }
inline float py_min(float a, float b) { return a < b ? a : b; }
inline long py_max(long a, long b) { return a > b ? a : b; }
inline float py_max(float a, float b) { return a > b ? a : b; }

inline long py_round(float x) {  // round half to even, like Python
  float f = (float)floor(x);
  float d = x - f;
  if (d > 0.5f || (d == 0.5f && fmod(f, 2.0f) != 0)) f += 1.0f;
  return (long)f;
}
inline float round_to(float x, long digits) {
  float m = (float)pow(10.0, (double)digits);
  return py_round(x * m) / m;
}

inline unsigned long seconds_to_ms(float s) { return s <= 0 ? 0UL : (unsigned long)(s * 1000.0f + 0.5f); }

inline float map_range(float v, float in_min, float in_max, float out_min, float out_max) {
  if (in_max == in_min) return out_min;
  return out_min + (v - in_min) * (out_max - out_min) / (in_max - in_min);
}
inline long clamp(long v, long lo, long hi) { return v < lo ? lo : (v > hi ? hi : v); }
inline float clamp(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

inline float clamp01(float v) { return v < 0 ? 0.0f : (v > 1 ? 1.0f : v); }

// write a 0..1 level: digital at the ends, PWM in between
inline void level_write(int pin, float v, bool active_high, bool& pwm) {
  if (v <= 0.0f || v >= 1.0f) {
    if (pwm) { pinMode(pin, OUTPUT); pwm = false; }
    digitalWrite(pin, ((v >= 1.0f) == active_high) ? HIGH : LOW);
  } else {
    int duty = (int)(v * 255.0f + 0.5f);
    analogWrite(pin, active_high ? duty : 255 - duty);
    pwm = true;
  }
}

// ----------------------------------------------------- background effects
// Anything that animates on its own (led.pulse(background=True)) registers here.
// run_background() advances them; it runs every pass of loop(), inside sleep()
// and inside every wait, so effects keep going whatever the script is doing.

class Effect {
 public:
  virtual bool tick(unsigned long now) = 0;  // false once finished
};

const uint8_t MAX_EFFECTS = 16;
static Effect* effects_[MAX_EFFECTS] = {};

inline void effect_add(Effect* e) {
  for (uint8_t i = 0; i < MAX_EFFECTS; i++) if (effects_[i] == e) return;
  for (uint8_t i = 0; i < MAX_EFFECTS; i++) if (!effects_[i]) { effects_[i] = e; return; }
}
inline void effect_remove(Effect* e) {
  for (uint8_t i = 0; i < MAX_EFFECTS; i++) if (effects_[i] == e) effects_[i] = nullptr;
}
inline bool effects_running() {
  for (uint8_t i = 0; i < MAX_EFFECTS; i++) if (effects_[i]) return true;
  return false;
}
inline void run_background() {
  unsigned long now = ::millis();
  for (uint8_t i = 0; i < MAX_EFFECTS; i++) {
    Effect* e = effects_[i];
    if (e && !e->tick(now) && effects_[i] == e) effects_[i] = nullptr;
  }
}

// delay() that keeps background effects running
inline void wait_ms(unsigned long ms) {
  unsigned long start = ::millis();
  if (!effects_running()) { delay(ms); return; }
  while (::millis() - start < ms) run_background();
}

inline void sleep(float seconds) { if (seconds > 0) wait_ms(seconds_to_ms(seconds)); }

// poll until the pin reads `level`; false on timeout (seconds, -1 = forever)
inline bool wait_level(int pin, int level, float timeout) {
  unsigned long start = ::millis();
  while (digitalRead(pin) != level) {
    if (timeout >= 0 && ::millis() - start >= seconds_to_ms(timeout)) return false;
    wait_ms(5);
  }
  return true;
}

// --------------------------------------------------------------- outputs

class DigitalOut {
 public:
  DigitalOut(int pin, bool initial = false) : pin_(pin), value_(initial) {}
  void begin() { pinMode(pin_, OUTPUT); digitalWrite(pin_, value_ ? HIGH : LOW); }
  void on() { set_value(true); }
  void off() { set_value(false); }
  void toggle() { set_value(!value_); }
  bool value() { return value_; }
  void set_value(bool v) { value_ = v; digitalWrite(pin_, v ? HIGH : LOW); }

 private:
  int pin_;
  bool value_;
};

const uint8_t FX_NONE = 0, FX_BLINK = 1, FX_PULSE = 2;

class Led : public Effect {
 public:
  Led(int pin, bool active_high = true, float max_power = 1.0f)
      : pin_(pin), active_high_(active_high), max_(clamp01(max_power)) {}
  void begin() { pinMode(pin_, OUTPUT); level_write(pin_, 0.0f, active_high_, pwm_); }
  void on() { set_brightness(1.0f); }
  void off() { set_brightness(0.0f); }
  void toggle() { set_brightness(level_ > 0.0f ? 0.0f : 1.0f); }
  bool is_lit() { return level_ * max_ > 0.0f; }
  float brightness() { return level_; }
  void set_brightness(float v) {  // also stops a blink/pulse
    stop_effect();
    show_(v);
  }
  float max_power() { return max_; }
  void set_max_power(float v) {
    max_ = clamp01(v);
    level_write(pin_, level_ * max_, active_high_, pwm_);
  }
  void blink(long times = -1, float on_time = 0.5f, float off_time = -1.0f, bool background = false) {
    if (off_time < 0) off_time = on_time;
    start_effect(FX_BLINK, times, seconds_to_ms(on_time), seconds_to_ms(off_time), 0, background, !background);
  }
  void pulse(long times = -1, float fade_time = 1.0f, bool background = false) {
    unsigned long f = seconds_to_ms(fade_time);
    start_effect(FX_PULSE, times, f, f, 0, background, !background);
  }

  // used by blink/pulse and LedGroup. times < 0 means "not given": once, or forever in the background
  void start_effect(uint8_t kind, long times, unsigned long a, unsigned long b, unsigned long delay_ms,
                    bool background, bool wait) {
    stop_effect();
    kind_ = kind;
    times_ = times >= 0 ? times : (background ? -1 : 1);
    a_ = a ? a : 1;
    b_ = b;
    t0_ = ::millis() + delay_ms;
    effect_add(this);
    if (wait) while (kind_ != FX_NONE) run_background();
  }
  void stop_effect() {
    if (kind_ != FX_NONE) { kind_ = FX_NONE; effect_remove(this); }
  }
  bool effect_running() { return kind_ != FX_NONE; }
  bool tick(unsigned long now) override {
    if (kind_ == FX_NONE) return false;
    if ((long)(now - t0_) < 0) { show_(0.0f); return true; }  // staggered start
    unsigned long e = now - t0_, period = a_ + b_, n = e / period, ph = e % period;
    bool done = times_ >= 0 && (n >= (unsigned long)times_ ||
                                (kind_ == FX_BLINK && n + 1 == (unsigned long)times_ && ph >= a_));
    if (done) { kind_ = FX_NONE; show_(0.0f); return false; }
    if (kind_ == FX_BLINK) {
      show_(ph < a_ ? 1.0f : 0.0f);
    } else {
      float x = ph < a_ ? (float)ph / a_ : (float)(period - ph) / b_;
      show_(x * x);  // squared looks even to the eye
    }
    return true;
  }

 private:
  void show_(float v) {
    v = clamp01(v);
    if (v == level_ && written_) return;
    level_ = v;
    written_ = true;
    level_write(pin_, level_ * max_, active_high_, pwm_);
  }
  int pin_;
  bool active_high_;
  float max_;
  float level_ = 0.0f;
  bool pwm_ = false;
  bool written_ = false;
  uint8_t kind_ = FX_NONE;
  long times_ = 0;
  unsigned long a_ = 1, b_ = 0, t0_ = 0;
};

class LedGroup {
 public:
  LedGroup(Led* a, Led* b = nullptr, Led* c = nullptr, Led* d = nullptr,
           Led* e = nullptr, Led* f = nullptr, Led* g = nullptr, Led* h = nullptr)
      : leds_{a, b, c, d, e, f, g, h} {
    while (n_ < 8 && leds_[n_]) n_++;
  }
  void begin() {}
  void on() { for (uint8_t i = 0; i < n_; i++) leds_[i]->on(); }
  void off() { for (uint8_t i = 0; i < n_; i++) leds_[i]->off(); }
  void toggle() { if (is_lit()) off(); else on(); }
  bool is_lit() {
    for (uint8_t i = 0; i < n_; i++) if (leds_[i]->is_lit()) return true;
    return false;
  }
  float brightness() { return n_ ? leds_[0]->brightness() : 0.0f; }
  void set_brightness(float v) { for (uint8_t i = 0; i < n_; i++) leds_[i]->set_brightness(v); }
  float max_power() { return n_ ? leds_[0]->max_power() : 1.0f; }
  void set_max_power(float v) { for (uint8_t i = 0; i < n_; i++) leds_[i]->set_max_power(v); }
  void blink(long times = -1, float on_time = 0.5f, float off_time = -1.0f, float stagger = 0.0f,
             bool background = false) {
    if (off_time < 0) off_time = on_time;
    start_(FX_BLINK, times, seconds_to_ms(on_time), seconds_to_ms(off_time), stagger, background);
  }
  void pulse(long times = -1, float fade_time = 1.0f, float stagger = 0.0f, bool background = false) {
    unsigned long f = seconds_to_ms(fade_time);
    start_(FX_PULSE, times, f, f, stagger, background);
  }

 private:
  void start_(uint8_t kind, long times, unsigned long a, unsigned long b, float stagger, bool background) {
    for (uint8_t i = 0; i < n_; i++)
      leds_[i]->start_effect(kind, times, a, b, seconds_to_ms(stagger * i), background, false);
    if (background) return;
    for (;;) {
      bool busy = false;
      for (uint8_t i = 0; i < n_; i++) busy = busy || leds_[i]->effect_running();
      if (!busy) return;
      run_background();
    }
  }
  Led* leds_[8];
  uint8_t n_ = 0;
};

class Buzzer {
 public:
  Buzzer(int pin, bool active_high = true) : pin_(pin), active_high_(active_high) {}
  void begin() { pinMode(pin_, OUTPUT); write_(false); }
  void on() { write_(true); }
  void off() { no_tone(); write_(false); }
  void toggle() { if (active_) off(); else on(); }
  bool is_active() { return active_; }
  void beep(long times = 1, float on_time = 0.1f, float off_time = -1.0f) {
    if (off_time < 0) off_time = on_time;
    for (long i = 0; i < times; i++) {
      on();
      sleep(on_time);
      off();
      if (i < times - 1) sleep(off_time);
    }
  }
  void tone(float frequency, float duration = -1.0f) {
    ::tone(pin_, (unsigned int)frequency);
    toning_ = true;
    active_ = true;
    if (duration >= 0) {
      sleep(duration);
      no_tone();
    }
  }
  void no_tone() {
    if (!toning_) return;
    ::noTone(pin_);
    toning_ = false;
    write_(false);
  }

 private:
  void write_(bool on) {
    active_ = on;
    digitalWrite(pin_, (on == active_high_) ? HIGH : LOW);
  }
  int pin_;
  bool active_high_;
  bool active_ = false;
  bool toning_ = false;
};

class RGBLed {
 public:
  RGBLed(int red, int green, int blue, bool active_high = true, float max_power = 1.0f)
      : pins_{red, green, blue}, active_high_(active_high), max_(clamp01(max_power)) {}
  void begin() {
    for (int i = 0; i < 3; i++) pinMode(pins_[i], OUTPUT);
    apply_();
  }
  void on() { set_color(1.0f, 1.0f, 1.0f); }
  void off() { set_color(0.0f, 0.0f, 0.0f); }
  void toggle() { if (is_lit()) off(); else on(); }
  void set_color(float red, float green, float blue) {
    level_[0] = clamp01(red);
    level_[1] = clamp01(green);
    level_[2] = clamp01(blue);
    apply_();
  }
  float red() { return level_[0]; }
  float green() { return level_[1]; }
  float blue() { return level_[2]; }
  void set_red(float v) { level_[0] = clamp01(v); apply_(); }
  void set_green(float v) { level_[1] = clamp01(v); apply_(); }
  void set_blue(float v) { level_[2] = clamp01(v); apply_(); }
  bool is_lit() { return max_ > 0 && (level_[0] > 0 || level_[1] > 0 || level_[2] > 0); }
  float max_power() { return max_; }
  void set_max_power(float v) { max_ = clamp01(v); apply_(); }

 private:
  void apply_() {
    for (int i = 0; i < 3; i++) level_write(pins_[i], level_[i] * max_, active_high_, pwm_[i]);
  }
  int pins_[3];
  bool active_high_;
  float max_;
  float level_[3] = {0.0f, 0.0f, 0.0f};
  bool pwm_[3] = {false, false, false};
};

class Relay {
 public:
  Relay(int pin, bool active_high = true) : pin_(pin), active_high_(active_high) {}
  void begin() { pinMode(pin_, OUTPUT); write_(false); }
  void on() { write_(true); }
  void off() { write_(false); }
  void toggle() { write_(!active_); }
  bool is_active() { return active_; }

 private:
  void write_(bool on) {
    active_ = on;
    digitalWrite(pin_, (on == active_high_) ? HIGH : LOW);
  }
  int pin_;
  bool active_high_;
  bool active_ = false;
};

class Motor {
 public:
  Motor(int forward, int backward, int enable = -1) : fwd_(forward), back_(backward), en_(enable) {}
  void begin() {
    pinMode(fwd_, OUTPUT);
    pinMode(back_, OUTPUT);
    if (en_ >= 0) pinMode(en_, OUTPUT);
    set_speed(0.0f);
  }
  void forward(float speed = 1.0f) { set_speed(clamp01(speed)); }
  void backward(float speed = 1.0f) { set_speed(-clamp01(speed)); }
  void stop() { set_speed(0.0f); }
  void reverse() { set_speed(-speed_); }
  float speed() { return speed_; }
  bool is_active() { return speed_ != 0.0f; }
  void set_speed(float s) {
    if (s < -1) s = -1;
    if (s > 1) s = 1;
    speed_ = s;
    float mag = fabs(s);
    if (en_ >= 0) {
      digitalWrite(fwd_, s > 0 ? HIGH : LOW);
      digitalWrite(back_, s < 0 ? HIGH : LOW);
      level_write(en_, mag, true, en_pwm_);
    } else {
      level_write(fwd_, s > 0 ? mag : 0.0f, true, fwd_pwm_);
      level_write(back_, s < 0 ? mag : 0.0f, true, back_pwm_);
    }
  }

 private:
  int fwd_, back_, en_;
  float speed_ = 0.0f;
  bool fwd_pwm_ = false, back_pwm_ = false, en_pwm_ = false;
};

// 4-wire unipolar stepper (28BYJ-48 + ULN2003), half-stepping
class Stepper {
 public:
  Stepper(int in1, int in2, int in3, int in4, long steps_per_rev = 4096)
      : pins_{in1, in2, in3, in4}, spr_(steps_per_rev > 0 ? steps_per_rev : 1) {}
  void begin() {
    for (int i = 0; i < 4; i++) pinMode(pins_[i], OUTPUT);
    release();
  }
  void step(long steps) {
    long dir = steps < 0 ? -1 : 1;
    long n = steps * dir;
    unsigned long us = (unsigned long)(60000000.0f / (rpm_ * spr_));
    unsigned long t = micros();
    for (long i = 0; i < n; i++) {
      phase_ = (phase_ + dir + 8) % 8;
      write_phase_();
      position_ += dir;
      while (micros() - t < us) {}
      t += us;
    }
  }
  void rotate(float degrees) { step(py_round(degrees / 360.0f * spr_)); }
  void release() {
    for (int i = 0; i < 4; i++) digitalWrite(pins_[i], LOW);
  }
  float rpm() { return rpm_; }
  void set_rpm(float r) { rpm_ = r < 0.1f ? 0.1f : r; }
  long position() { return position_; }

 private:
  void write_phase_() {
    static const uint8_t seq[8] = {0x1, 0x3, 0x2, 0x6, 0x4, 0xC, 0x8, 0x9};  // bit0 = in1
    for (int i = 0; i < 4; i++) digitalWrite(pins_[i], (seq[phase_] >> i) & 1 ? HIGH : LOW);
  }
  int pins_[4];
  long spr_;
  float rpm_ = 10.0f;
  long position_ = 0;
  long phase_ = 7;
};

#ifdef TWINPIN_USE_SERVO
class Servo {
 public:
  Servo(int pin, long min_pulse_us = 544, long max_pulse_us = 2400)
      : pin_(pin), min_(min_pulse_us), max_(max_pulse_us) {}
  void begin() {}
  long angle() { return angle_; }
  void set_angle(long a) {
    if (a < 0) a = 0;
    if (a > 180) a = 180;
    if (!hw_.attached()) hw_.attach(pin_, min_, max_);
    angle_ = a;
    hw_.write((int)a);
  }
  void detach() { if (hw_.attached()) hw_.detach(); }

 private:
  ::Servo hw_;
  int pin_;
  int min_, max_;
  long angle_ = 90;
};
#endif

#ifdef TWINPIN_USE_WIRE
// HD44780 character LCD on a PCF8574 I2C backpack (P0=RS P1=RW P2=EN P3=backlight P4-P7=D4-D7)
class LCD {
 public:
  LCD(long address = 0x27, long cols = 16, long rows = 2)
      : addr_((uint8_t)address), cols_(cols), rows_(rows) {}
  void begin() {
    Wire.begin();
    delay(50);
    expander_(0);
    delay(10);
    write4_(0x30); delayMicroseconds(4500);
    write4_(0x30); delayMicroseconds(4500);
    write4_(0x30); delayMicroseconds(150);
    write4_(0x20);
    command_(0x28);  // 4-bit, 2 lines, 5x8
    command_(0x0C);  // display on, no cursor
    command_(0x06);  // left to right
    clear();
  }
  void clear() { command_(0x01); delayMicroseconds(2000); }
  void move_to(long col, long row) {
    static const uint8_t offsets[4] = {0x00, 0x40, 0x14, 0x54};
    if (row < 0) row = 0;
    if (row >= rows_) row = rows_ - 1;
    if (row > 3) row = 3;
    if (col < 0) col = 0;
    if (col >= cols_) col = cols_ - 1;
    command_(0x80 | (offsets[row] + col));
  }
  void write(const String& text) {
    for (unsigned int i = 0; i < text.length(); i++) data_((uint8_t)text[i]);
  }
  void write_line(const String& text, long row = 0) {
    move_to(0, row);
    for (long i = 0; i < cols_; i++) data_(i < (long)text.length() ? (uint8_t)text[i] : ' ');
  }
  bool backlight() { return backlight_; }
  void set_backlight(bool on) { backlight_ = on; expander_(0); }

 private:
  enum { RS = 0x01, EN = 0x04, BL = 0x08 };
  void expander_(uint8_t data) {
    Wire.beginTransmission(addr_);
    Wire.write(data | (backlight_ ? BL : 0));
    Wire.endTransmission();
  }
  void write4_(uint8_t data) {
    expander_(data | EN);
    delayMicroseconds(1);
    expander_(data & ~EN);
    delayMicroseconds(50);
  }
  void send_(uint8_t value, uint8_t mode) {
    write4_((value & 0xF0) | mode);
    write4_(((value << 4) & 0xF0) | mode);
  }
  void command_(uint8_t v) { send_(v, 0); }
  void data_(uint8_t v) { send_(v, RS); }
  uint8_t addr_;
  long cols_, rows_;
  bool backlight_ = true;
};
#endif

// ---------------------------------------------------------------- inputs

class DigitalIn {
 public:
  DigitalIn(int pin, bool pull_up = false) : pin_(pin), pull_up_(pull_up) {}
  void begin() { pinMode(pin_, pull_up_ ? INPUT_PULLUP : INPUT); }
  bool value() { return digitalRead(pin_) == HIGH; }

 private:
  int pin_;
  bool pull_up_;
};

class Button {
 public:
  Button(int pin, bool pull_up = true) : pin_(pin), pull_up_(pull_up) {}
  void begin() {
    pinMode(pin_, pull_up_ ? INPUT_PULLUP : INPUT);
    last_ = is_pressed();
  }
  bool is_pressed() { return (digitalRead(pin_) == LOW) == pull_up_; }
  bool just_pressed() {
    poll_();
    bool hit = press_;
    press_ = false;
    return hit;
  }
  bool just_released() {
    poll_();
    bool hit = release_;
    release_ = false;
    return hit;
  }
  bool was_pressed() { return just_pressed(); }  // old name
  bool wait_for_press(float timeout = -1.0f) { return wait_(true, timeout); }
  bool wait_for_release(float timeout = -1.0f) { return wait_(false, timeout); }
  float held_time() {
    if (!is_pressed()) { holding_ = false; return 0.0f; }
    if (!holding_) { holding_ = true; held_since_ = ::millis(); }
    return (::millis() - held_since_) / 1000.0f;
  }

 private:
  void poll_() {
    bool now = is_pressed();
    unsigned long t = ::millis();
    if (now != last_ && t - changed_at_ >= 20) {  // ignore contact bounce
      changed_at_ = t;
      last_ = now;
      press_ = now;
      release_ = !now;
    }
  }
  bool wait_(bool pressed, float timeout) {
    unsigned long start = ::millis();
    while (is_pressed() != pressed) {
      if (timeout >= 0 && ::millis() - start >= seconds_to_ms(timeout)) return false;
      wait_ms(5);
    }
    last_ = pressed;
    changed_at_ = ::millis();
    press_ = release_ = false;
    return true;
  }
  int pin_;
  bool pull_up_;
  bool last_ = false;
  bool press_ = false;
  bool release_ = false;
  unsigned long changed_at_ = 0;
  bool holding_ = false;
  unsigned long held_since_ = 0;
};

class MotionSensor {
 public:
  MotionSensor(int pin, bool pull_up = false) : pin_(pin), pull_up_(pull_up) {}
  void begin() { pinMode(pin_, pull_up_ ? INPUT_PULLUP : INPUT); }
  bool motion_detected() { return digitalRead(pin_) == HIGH; }
  bool wait_for_motion(float timeout = -1.0f) { return wait_level(pin_, HIGH, timeout); }
  bool wait_for_no_motion(float timeout = -1.0f) { return wait_level(pin_, LOW, timeout); }

 private:
  int pin_;
  bool pull_up_;
};

class LineSensor {
 public:
  LineSensor(int pin, bool active_low = true) : pin_(pin), active_low_(active_low) {}
  void begin() { pinMode(pin_, INPUT); }
  bool line_detected() { return digitalRead(pin_) == (active_low_ ? LOW : HIGH); }

 private:
  int pin_;
  bool active_low_;
};

// HC-SR04 ultrasonic
class DistanceSensor {
 public:
  DistanceSensor(int echo, int trigger, float max_distance = 2.0f)
      : echo_(echo), trig_(trigger), max_(max_distance) {}
  void begin() {
    pinMode(trig_, OUTPUT);
    digitalWrite(trig_, LOW);
    pinMode(echo_, INPUT);
  }
  float distance() {
    digitalWrite(trig_, LOW);
    delayMicroseconds(2);
    digitalWrite(trig_, HIGH);
    delayMicroseconds(10);
    digitalWrite(trig_, LOW);
    unsigned long timeout = (unsigned long)(max_ * 2.0f / 343.0f * 1000000.0f) + 2000;
    unsigned long us = pulseIn(echo_, HIGH, timeout);
    if (us == 0) return max_;
    float d = us * 343.0f / 2000000.0f;
    return d > max_ ? max_ : d;
  }
  float distance_cm() { return distance() * 100.0f; }

 private:
  int echo_, trig_;
  float max_;
};

// DHT11 / DHT22 temperature + humidity
class DHT {
 public:
  DHT(int pin, long model = 11) : pin_(pin), model_(model) {}
  void begin() { pinMode(pin_, INPUT_PULLUP); }
  float temperature() { refresh_(); return temp_; }
  float humidity() { refresh_(); return hum_; }

 private:
  static const uint32_t TIMEOUT = 0xFFFFFFFFUL;
  void refresh_() {
    unsigned long now = ::millis();
    if (tried_ && now - last_read_ < 2000) return;
    tried_ = true;
    last_read_ = now;
    uint8_t b[5];
    if (!read_(b)) return;
    if (model_ == 11) {
      hum_ = b[0] + b[1] * 0.1f;
      temp_ = b[2] + (b[3] & 0x7F) * 0.1f;
      if (b[3] & 0x80) temp_ = -temp_;
    } else {
      hum_ = ((b[0] << 8) | b[1]) * 0.1f;
      temp_ = (((b[2] & 0x7F) << 8) | b[3]) * 0.1f;
      if (b[2] & 0x80) temp_ = -temp_;
    }
  }
  // loop iterations spent at `level`; TIMEOUT if it lasts over ~1 ms
  uint32_t expect_(int level) {
    uint32_t count = 0;
    uint32_t limit = microsecondsToClockCycles(1000);
    while (digitalRead(pin_) == level) {
      if (count++ >= limit) return TIMEOUT;
    }
    return count;
  }
  bool read_(uint8_t* b) {
    for (int i = 0; i < 5; i++) b[i] = 0;
    pinMode(pin_, INPUT_PULLUP);
    delay(1);
    pinMode(pin_, OUTPUT);
    digitalWrite(pin_, LOW);
    if (model_ == 11) delay(20); else delayMicroseconds(1100);
    bool ok = true;
    noInterrupts();
    pinMode(pin_, INPUT_PULLUP);
    delayMicroseconds(55);
    if (expect_(LOW) == TIMEOUT || expect_(HIGH) == TIMEOUT) ok = false;
    for (int i = 0; ok && i < 40; i++) {
      uint32_t lo = expect_(LOW);
      uint32_t hi = expect_(HIGH);
      if (lo == TIMEOUT || hi == TIMEOUT) { ok = false; break; }
      b[i / 8] <<= 1;
      if (hi > lo) b[i / 8] |= 1;
    }
    interrupts();
    return ok && b[4] == (uint8_t)(b[0] + b[1] + b[2] + b[3]);
  }
  int pin_;
  long model_;
  float temp_ = NAN, hum_ = NAN;
  bool tried_ = false;
  unsigned long last_read_ = 0;
};

class AnalogIn {
 public:
  AnalogIn(int pin) : pin_(pin) {}
  void begin() {
#if defined(ARDUINO_ARCH_ESP32)
    analogReadResolution(10);
#endif
  }
  long raw() { return analogRead(pin_); }
  float value() { return raw() / 1023.0f; }

 private:
  int pin_;
};

class Potentiometer : public AnalogIn {
 public:
  Potentiometer(int pin) : AnalogIn(pin) {}
};

// LDR in a voltage divider: higher = brighter
class LightSensor : public AnalogIn {
 public:
  LightSensor(int pin) : AnalogIn(pin) {}
};

// ---------------------------------------------------------------- timing

class Timer {
 public:
  Timer(float interval) : interval_ms_(seconds_to_ms(interval)) {}
  void begin() { start_ = ::millis(); }
  bool ready() {
    unsigned long now = ::millis();
    if (now - start_ < interval_ms_) return false;
    start_ += interval_ms_;
    if (now - start_ >= interval_ms_) start_ = now;  // fell far behind: don't fire a burst
    return true;
  }
  float elapsed() { return (::millis() - start_) / 1000.0f; }
  float interval() { return interval_ms_ / 1000.0f; }
  void set_interval(float s) { interval_ms_ = seconds_to_ms(s); }
  void reset() { start_ = ::millis(); }

 private:
  unsigned long interval_ms_;
  unsigned long start_ = 0;
};

}  // namespace twinpin
