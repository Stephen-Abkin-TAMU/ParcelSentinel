#include "two_cell.h"

#include <math.h>

namespace sentinel {

namespace {
// |det| / (|a| |b|) is the sine of the angle between the two placements'
// (dA, dB) vectors; below this they are too alike to solve reliably.
constexpr double MIN_SEPARATION = 0.2;
constexpr double MIN_COUNTS_PER_G = 0.5;  // smaller means no measurable change
}  // namespace

bool solveTwoCellScale(const double a[2], double w1, const double b[2], double w2,
                       float factor[2]) {
  if (!(w1 > 0) || !(w2 > 0)) return false;
  double det = a[0] * b[1] - a[1] * b[0];
  double norms = hypot(a[0], a[1]) * hypot(b[0], b[1]);
  if (!(norms > 0) || fabs(det) < MIN_SEPARATION * norms) return false;
  // grams per count for each cell
  double k[2] = {(w1 * b[1] - w2 * a[1]) / det, (a[0] * w2 - b[0] * w1) / det};
  for (int i = 0; i < 2; ++i) {
    if (!isfinite(k[i]) || k[i] == 0) return false;
    double f = 1.0 / k[i];
    if (fabs(f) < MIN_COUNTS_PER_G) return false;
    factor[i] = (float)f;
  }
  return true;
}

}  // namespace sentinel
