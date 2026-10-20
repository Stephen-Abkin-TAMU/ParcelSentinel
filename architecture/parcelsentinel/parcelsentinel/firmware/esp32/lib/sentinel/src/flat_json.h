// Minimal parser for one flat JSON object, enough for the Pi <-> ESP32 protocol
// (see hal/protocol.py). Values may be strings, numbers, true/false or null.
// Nested objects/arrays, over-long keys/strings or too many fields fail the
// parse, so oversized or unexpected input is rejected rather than truncated.
// No heap use and no Arduino dependency, so it also builds on the host.
#pragma once

#include <stddef.h>

namespace sentinel {

struct JsonField {
  enum Kind { STR, NUM, BOOL, NUL };
  static const size_t KEY_MAX = 24;
  static const size_t STR_MAX = 48;
  char key[KEY_MAX];
  Kind kind;
  char str[STR_MAX];
  double num;
  bool b;
};

class FlatJson {
 public:
  static const int MAX_FIELDS = 12;

  // Returns false (and leaves size() == 0) if `text` is not one flat object.
  bool parse(const char* text);

  int size() const { return n_; }
  const JsonField* get(const char* key) const;
  bool getString(const char* key, const char** out) const;
  bool getNumber(const char* key, double* out) const;
  bool getBool(const char* key, bool* out) const;

 private:
  JsonField fields_[MAX_FIELDS];
  int n_ = 0;
};

// Copies `in` into `out` (capacity `cap`, always NUL-terminated) with JSON
// string escaping. Drops control characters. Returns false if truncated.
bool jsonEscape(const char* in, char* out, size_t cap);

}  // namespace sentinel
