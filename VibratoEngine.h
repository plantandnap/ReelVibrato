#pragma once

#include <algorithm>
#include <cmath>
#include <vector>

namespace rv
{
/**
    Sine-wave vibrato: a short delay line whose read position is swept by a sine LFO.

    * RATE  - LFO frequency in Hz.
    * DEPTH - 0..1, scaled to a peak pitch deviation of +/- maxCents.

    Depth is defined in pitch (cents), not in delay time, so a given depth setting gives the
    same amount of pitch wobble at every rate.  For a delay d(t) = D0 + A*sin(2*pi*f*t) the
    instantaneous pitch ratio is 1 - 2*pi*f*A*cos(2*pi*f*t), hence A = r / (2*pi*f) with
    r = cents * ln2 / 1200.  At very slow rates that would need a very long delay, so A is
    capped at maxAmplitudeSeconds (full depth is reached down to roughly 0.3 Hz; slower than
    that the available deviation tapers off).

    The centre delay D0 is a fixed whole number of samples (reported as plug-in latency), so the
    bypassed path is the same signal delayed by exactly the same amount and switching between
    active/bypassed is click-free and time-aligned.
*/
class VibratoEngine
{
public:
    static constexpr double maxCents            = 100.0;   // depth = 1.0  ->  +/- 100 cents
    static constexpr double maxAmplitudeSeconds = 0.030;   // cap on the delay sweep amplitude (+/-)
    static constexpr double centreDelaySeconds  = 0.031;   // fixed latency (> maxAmplitude + margin)

    void prepare (double newSampleRate, int newNumChannels)
    {
        sampleRate  = newSampleRate;
        numChannels = std::max (1, newNumChannels);

        centreSamples = (int) std::lround (centreDelaySeconds * sampleRate);
        maxAmplitudeSamples = maxAmplitudeSeconds * sampleRate;

        int size = 1;
        while (size < centreSamples + (int) std::ceil (maxAmplitudeSamples) + 16)
            size <<= 1;
        bufferMask = size - 1;

        buffers.assign ((size_t) numChannels, std::vector<float> ((size_t) size, 0.0f));

        // ~15 ms one-pole smoothing for parameters, ~10 ms for the bypass crossfade
        smoothCoeff = 1.0 - std::exp (-1.0 / (0.015 * sampleRate));
        fadeCoeff   = 1.0 - std::exp (-1.0 / (0.010 * sampleRate));

        reset();
    }

    void reset()
    {
        for (auto& b : buffers)
            std::fill (b.begin(), b.end(), 0.0f);

        writeIndex = 0;
        phase      = 0.0;
        needsSnap  = true;
    }

    int getLatencySamples() const noexcept { return centreSamples; }

    /** Processes numSamples in place.  rateHz: LFO frequency. depth: 0..1. active: false = bypassed. */
    void process (float* const* channels, int numChannelsToProcess, int numSamples,
                  float rateHz, float depth01, bool active) noexcept
    {
        if (buffers.empty())
            return;

        const int chans = std::min (numChannelsToProcess, numChannels);
        const double rateTarget  = std::clamp ((double) rateHz, 0.01, 200.0);
        const double depthTarget = std::clamp ((double) depth01, 0.0, 1.0);
        const double fadeTarget  = active ? 1.0 : 0.0;

        if (needsSnap)
        {
            rateSmoothed  = rateTarget;
            depthSmoothed = depthTarget;
            fadeSmoothed  = fadeTarget;
            needsSnap     = false;
        }

        constexpr double twoPi = 6.283185307179586476925286766559;
        constexpr double ln2   = 0.69314718055994530942;

        for (int i = 0; i < numSamples; ++i)
        {
            rateSmoothed  += (rateTarget  - rateSmoothed)  * smoothCoeff;
            depthSmoothed += (depthTarget - depthSmoothed) * smoothCoeff;
            fadeSmoothed  += (fadeTarget  - fadeSmoothed)  * fadeCoeff;

            phase += rateSmoothed / sampleRate;
            phase -= std::floor (phase);

            const double omega  = twoPi * rateSmoothed;                       // rad/s
            const double ratio  = depthSmoothed * maxCents * ln2 / 1200.0;    // peak pitch ratio deviation
            const double ampSec = std::min (ratio / omega, maxAmplitudeSeconds);
            const double ampSmp = ampSec * sampleRate;

            const double delaySamples = (double) centreSamples + ampSmp * std::sin (twoPi * phase);
            const int    n    = (int) delaySamples;            // delaySamples >= 1 ms, so n >= 1
            const float  frac = (float) (delaySamples - (double) n);
            const float  t    = 1.0f - frac;                   // position between the older and newer neighbour

            const float wetGain = (float) fadeSmoothed;
            const float dryGain = 1.0f - wetGain;

            for (int ch = 0; ch < chans; ++ch)
            {
                auto& buf = buffers[(size_t) ch];
                float* data = channels[ch];

                buf[(size_t) writeIndex] = data[i];

                const float xm1 = buf[(size_t) ((writeIndex - n - 2) & bufferMask)];
                const float x0  = buf[(size_t) ((writeIndex - n - 1) & bufferMask)];
                const float x1  = buf[(size_t) ((writeIndex - n)     & bufferMask)];
                const float x2  = buf[(size_t) ((writeIndex - n + 1) & bufferMask)];

                // cubic Hermite interpolation
                const float c1 = 0.5f * (x1 - xm1);
                const float c2 = xm1 - 2.5f * x0 + 2.0f * x1 - 0.5f * x2;
                const float c3 = 0.5f * (x2 - xm1) + 1.5f * (x0 - x1);
                const float wet = ((c3 * t + c2) * t + c1) * t + x0;

                const float dry = buf[(size_t) ((writeIndex - centreSamples) & bufferMask)];

                data[i] = wetGain * wet + dryGain * dry;
            }

            writeIndex = (writeIndex + 1) & bufferMask;
        }

        // Channels beyond what we were prepared for are passed through untouched.
    }

private:
    double sampleRate = 44100.0;
    int numChannels = 2;
    int centreSamples = 1367;
    double maxAmplitudeSamples = 1323.0;

    std::vector<std::vector<float>> buffers;
    int bufferMask = 0;
    int writeIndex = 0;

    double phase = 0.0;
    double rateSmoothed = 5.0, depthSmoothed = 0.0, fadeSmoothed = 1.0;
    double smoothCoeff = 0.001, fadeCoeff = 0.002;
    bool needsSnap = true;
};

} // namespace rv
