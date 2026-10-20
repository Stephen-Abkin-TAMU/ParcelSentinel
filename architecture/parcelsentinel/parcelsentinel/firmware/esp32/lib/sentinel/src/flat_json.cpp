#include "flat_json.h"

#include <stdlib.h>
#include <string.h>

namespace sentinel {

namespace {

const char* skipWs(const char* p) {
  while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') ++p;
  return p;
}

// Parses a JSON string starting at the opening quote. Returns the position
// after the closing quote, or nullptr on error/overflow.
const char* parseString(const char* p, char* out, size_t cap) {
  if (*p != '"') return nullptr;
  ++p;
  size_t n = 0;
  while (*p && *p != '"') {
    char c = *p++;
    if ((unsigned char)c < 0x20) return nullptr;
    if (c == '\\') {
      char e = *p++;
      switch (e) {
        case '"': c = '"'; break;
        case '\\': c = '\\'; break;
        case '/': c = '/'; break;
        case 'n': c = '\n'; break;
        case 't': c = '\t'; break;
        case 'r': c = '\r'; break;
        case 'b': c = '\b'; break;
        case 'f': c = '\f'; break;
        default: return nullptr;  // \uXXXX is not needed by the protocol
      }
    }
    if (n + 1 >= cap) return nullptr;
    out[n++] = c;
  }
  if (*p != '"') return nullptr;
  out[n] = '\0';
  return p + 1;
}

}  // namespace

bool FlatJson::parse(const char* text) {
  n_ = 0;
  const char* p = skipWs(text);
  if (*p++ != '{') return false;
  p = skipWs(p);
  if (*p == '}') return *skipWs(p + 1) == '\0';
  while (true) {
    if (n_ >= MAX_FIELDS) { n_ = 0; return false; }
    JsonField& f = fields_[n_];
    p = parseString(skipWs(p), f.key, JsonField::KEY_MAX);
    if (!p) { n_ = 0; return false; }
    p = skipWs(p);
    if (*p++ != ':') { n_ = 0; return false; }
    p = skipWs(p);
    if (*p == '"') {
      f.kind = JsonField::STR;
      p = parseString(p, f.str, JsonField::STR_MAX);
      if (!p) { n_ = 0; return false; }
    } else if (strncmp(p, "true", 4) == 0) {
      f.kind = JsonField::BOOL; f.b = true; p += 4;
    } else if (strncmp(p, "false", 5) == 0) {
      f.kind = JsonField::BOOL; f.b = false; p += 5;
    } else if (strncmp(p, "null", 4) == 0) {
      f.kind = JsonField::NUL; p += 4;
    } else if (*p == '-' || (*p >= '0' && *p <= '9')) {
      char* end = nullptr;
      f.num = strtod(p, &end);
      if (end == p) { n_ = 0; return false; }
      f.kind = JsonField::NUM;
      p = end;
    } else {
      n_ = 0;  // nested object/array or garbage
      return false;
    }
    f.str[0] = f.kind == JsonField::STR ? f.str[0] : '\0';
    ++n_;
    p = skipWs(p);
    if (*p == ',') { ++p; continue; }
    if (*p == '}') return *skipWs(p + 1) == '\0' ? true : (n_ = 0, false);
    n_ = 0;
    return false;
  }
}

const JsonField* FlatJson::get(const char* key) const {
  for (int i = 0; i < n_; ++i)
    if (strcmp(fields_[i].key, key) == 0) return &fields_[i];
  return nullptr;
}

bool FlatJson::getString(const char* key, const char** out) const {
  const JsonField* f = get(key);
  if (!f || f->kind != JsonField::STR) return false;
  *out = f->str;
  return true;
}

bool FlatJson::getNumber(const char* key, double* out) const {
  const JsonField* f = get(key);
  if (!f || f->kind != JsonField::NUM) return false;
  *out = f->num;
  return true;
}

bool FlatJson::getBool(const char* key, bool* out) const {
  const JsonField* f = get(key);
  if (!f || f->kind != JsonField::BOOL) return false;
  *out = f->b;
  return true;
}

bool jsonEscape(const char* in, char* out, size_t cap) {
  size_t n = 0;
  for (; *in; ++in) {
    char c = *in;
    if ((unsigned char)c < 0x20) continue;
    bool esc = c == '"' || c == '\\';
    if (n + (esc ? 2 : 1) >= cap) { out[n] = '\0'; return false; }
    if (esc) out[n++] = '\\';
    out[n++] = c;
  }
  out[n] = '\0';
  return true;
}

}  // namespace sentinel
