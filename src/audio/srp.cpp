#include "ee401/srp.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <complex>
#include <cstddef>
#include <vector>

namespace {
constexpr int frames = 2048;
constexpr int fft_size = 2 * frames;
constexpr int channels = 8;
constexpr double pi = 3.14159265358979323846;
using Complex = std::complex<double>;

struct Plan {
    std::array<int, fft_size> reverse{};
    std::array<Complex, fft_size / 2> roots{};
    std::array<double, frames> window{};

    Plan() {
        for (int i = 1; i < fft_size; ++i) {
            reverse[i] = (reverse[i / 2] / 2) + (i % 2) * (fft_size / 2);
        }
        for (int i = 0; i < fft_size / 2; ++i) {
            roots[i] = std::polar(1., -2 * pi * i / fft_size);
            window[i] = .5 - .5 * std::cos(2 * pi * i / (frames - 1));
        }
    }

    void transform(Complex* values, bool inverse = false) const {
        for (int i = 0; i < fft_size; ++i) {
            if (i < reverse[i]) std::swap(values[i], values[reverse[i]]);
        }
        for (int width = 2; width <= fft_size; width *= 2) {
            const int half = width / 2;
            const int step = fft_size / width;
            for (int base = 0; base < fft_size; base += width) {
                for (int i = 0; i < half; ++i) {
                    const auto root = roots[i * step];
                    const auto low = values[base + i];
                    const auto high = values[base + i + half] * (inverse ? std::conj(root) : root);
                    values[base + i] = low + high;
                    values[base + i + half] = low - high;
                }
            }
        }
        if (inverse) {
            for (int i = 0; i < fft_size; ++i) values[i] /= fft_size;
        }
    }
};

int index_for_lag(int lag) {
    return lag >= 0 ? lag : fft_size + lag;
}
}  // namespace

// Pre-centered samples are frame-major. Expected delays are pair-major.
// Bounds and expected delays are computed from the same configured geometry as Python.
extern "C" EE401_EXPORT int ee401_srp(const double* samples,
                                    const int* indices,
                                    const int* bounds,
                                    const double* expected,
                                    int pairs,
                                    int angles,
                                    double* scores) noexcept {
    if (!samples || !indices || !bounds || !expected || !scores ||
        pairs < 1 || pairs > 28 || angles < 1 || angles > 3600) return 1;
    try {
        static const Plan plan;
        std::array<bool, channels> active{};
        for (int i = 0; i < pairs; ++i) {
            const int left = indices[2 * i], right = indices[2 * i + 1];
            if (left < 0 || right < 0 || left >= channels || right >= channels ||
                left == right || bounds[i] < 0 || bounds[i] >= frames) return 1;
            active[left] = active[right] = true;
        }
        std::array<std::vector<Complex>, channels> spectra;
        for (int ch = 0; ch < channels; ++ch) {
            if (!active[ch]) continue;
            auto& spectrum = spectra[ch];
            spectrum.resize(fft_size);
            for (int i = 0; i < frames; ++i) spectrum[i] = samples[i * channels + ch] * plan.window[i];
            plan.transform(spectrum.data());
        }
        std::fill_n(scores, angles, 0.);
        std::vector<Complex> correlation(fft_size);
        for (int pair = 0; pair < pairs; ++pair) {
            const auto& left = spectra[indices[2 * pair]];
            const auto& right = spectra[indices[2 * pair + 1]];
            std::fill(correlation.begin(), correlation.end(), Complex{});
            constexpr int first = (200 * fft_size + 48000 - 1) / 48000;
            constexpr int last = 7500 * fft_size / 48000;
            for (int i = first; i <= last; ++i) {
                const auto cross = left[i] * std::conj(right[i]);
                correlation[i] = cross / std::max(std::abs(cross), 1e-12);
                correlation[fft_size - i] = std::conj(correlation[i]);
            }
            plan.transform(correlation.data(), true);
            for (int i = 0; i < angles; ++i) {
                const double lag = expected[static_cast<std::size_t>(pair) * angles + i];
                if (!std::isfinite(lag)) return 1;
                const double clipped = std::clamp(lag, -double(bounds[pair]), double(bounds[pair]));
                const int lo = static_cast<int>(std::floor(clipped));
                const int hi = std::min(lo + 1, bounds[pair]);
                const double fraction = clipped - lo;
                scores[i] += (1 - fraction) * correlation[index_for_lag(lo)].real()
                           + fraction * correlation[index_for_lag(hi)].real();
            }
        }
        for (int i = 0; i < angles; ++i) scores[i] /= pairs;
        return 0;
    } catch (...) {
        return 2;
    }
}
