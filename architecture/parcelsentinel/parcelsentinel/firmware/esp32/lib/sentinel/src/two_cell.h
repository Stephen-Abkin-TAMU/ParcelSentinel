// Calibration math for a platform resting on two load cells (A and B).
//
// The platform weight is dA / fA + dB / fB, where dX is cell X's raw HX711
// change from tare and fX its counts per gram. The cells' sensitivities can
// differ by ~10 % and either may be mounted reversed (negative counts), so
// each gets its own factor. One placement of a known weight cannot separate
// them; two placements with different load splits (weight toward A, then
// toward B) give two equations, solved here. No Arduino dependency.
#pragma once

namespace sentinel {

// a[], b[]: raw changes on cells A and B for placement 1 (w1 grams) and
// placement 2 (w2 grams). On success writes the counts-per-gram factors to
// factor[] and returns true. Fails when the placements split the load too
// similarly to tell the cells apart (e.g. both centered, or a dead cell).
bool solveTwoCellScale(const double a[2], double w1, const double b[2], double w2,
                       float factor[2]);

}  // namespace sentinel
