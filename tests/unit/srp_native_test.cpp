#include "ee401/srp.h"
#include <array>
#include <iostream>
#include <random>

int main() {
    constexpr int frames = 2048;
    std::array<double, frames * 8> pcm{};
    std::array<double, frames> base{};
    std::mt19937 rng(401);
    std::uniform_real_distribution<double> rand(-.2, .2);
    for (double& sample : base) sample = rand(rng);
    for (int t = 0; t < frames; ++t) {
        pcm[t * 8] = base[t];
        pcm[t * 8 + 1] = base[(t + frames - 3) % frames];
        pcm[t * 8 + 3] = base[(t + 2) % frames];
    }
    constexpr int indices[] = {0, 1, 0, 3, 1, 3};
    constexpr int bounds[] = {11, 11, 11};
    constexpr double lags[] = {-3, 3, 0, 2, -2, 0, 5, -5, 0};
    std::array<double, 3> scores{};
    if (ee401_srp(pcm.data(), indices, bounds, lags, 3, 3, scores.data()) != 0 ||
        !(scores[0] > .25 && scores[0] > scores[1] && scores[0] > scores[2])) {
        std::cerr << "Expected signed source delays were not preferred\n";
        return 1;
    }
    constexpr int invalid[] = {0, 9};
    if (ee401_srp(pcm.data(), invalid, bounds, lags, 1, 3, scores.data()) == 0) {
        std::cerr << "Out-of-range channel was accepted\n";
        return 1;
    }
    return 0;
}
