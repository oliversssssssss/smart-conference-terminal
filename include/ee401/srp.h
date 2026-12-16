#pragma once

#ifdef _WIN32
#ifdef EE401_BUILDING_DSP
#define EE401_EXPORT __declspec(dllexport)
#else
#define EE401_EXPORT __declspec(dllimport)
#endif
#else
#define EE401_EXPORT __attribute__((visibility("default")))
#endif

// Samples: 2048 frames × 8 interleaved, centered channels at 48 kHz.
// Indices: pairs × 2 channel indices. Bounds: pairs signed lag magnitudes.
// Expected: pairs × angles fractional lags. Scores: angles unnormalized confidence evidence.
extern "C" EE401_EXPORT int ee401_srp(const double* samples, const int* indices,
                                    const int* bounds, const double* expected,
                                    int pairs, int angles, double* scores) noexcept;
