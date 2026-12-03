// Standalone test driver for rv::VibratoEngine (no JUCE needed).
// usage: engine_test <sampleRate> <seconds> <rateHz> <depth01> <mode> <out.f32>
//   mode: active | bypass | toggle   (toggle = active, bypass at 40%, active again at 70%)
// Input is a 440 Hz sine at -6 dBFS. Output is mono float32.
#include "../Source/VibratoEngine.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <string>

int main (int argc, char** argv)
{
    if (argc < 7) { std::fprintf (stderr, "bad args\n"); return 2; }
    const double sr = std::atof (argv[1]);
    const double seconds = std::atof (argv[2]);
    const float rate = (float) std::atof (argv[3]);
    const float depth = (float) std::atof (argv[4]);
    const std::string mode = argv[5];
    const int total = (int) (sr * seconds);

    rv::VibratoEngine eng;
    eng.prepare (sr, 1);

    std::vector<float> out ((size_t) total);
    const int block = 512;
    std::vector<float> buf ((size_t) block);
    for (int pos = 0; pos < total; pos += block)
    {
        const int n = std::min (block, total - pos);
        for (int i = 0; i < n; ++i)
            buf[(size_t) i] = 0.5f * (float) std::sin (2.0 * M_PI * 440.0 * (double) (pos + i) / sr);

        bool active = true;
        if (mode == "bypass") active = false;
        if (mode == "toggle") { double p = (double) pos / total; active = !(p >= 0.4 && p < 0.7); }

        float* ch[1] = { buf.data() };
        eng.process (ch, 1, n, rate, depth, active);
        std::memcpy (out.data() + pos, buf.data(), (size_t) n * sizeof (float));
    }

    FILE* f = std::fopen (argv[6], "wb");
    std::fwrite (out.data(), sizeof (float), out.size(), f);
    std::fclose (f);
    std::printf ("latency %d\n", eng.getLatencySamples());
    return 0;
}
