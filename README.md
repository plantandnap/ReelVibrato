# Reel Vibrato

A VST3 vibrato effect with a 1960s reel-to-reel tape machine front panel.

![Reel Vibrato](Docs/screenshot.png)

## Controls

| Control | What it does | Range |
|---|---|---|
| **Rate** | Speed of the vibrato (sine LFO) | 0.1 Hz (slow sway) to 25 Hz (fast wobble); knob centre = 3 Hz |
| **Depth** | How much the pitch is modulated | 0 % (signal untouched) to 100 % (±100 cents, i.e. ±1 semitone) |
| **Power lamp** | Lit while the effect is active, dark when the host bypasses it | follows the host's bypass button |

- The reels turn at a fixed speed whenever the plug-in is active, whatever the knobs are set to. They coast to a stop when bypassed.
- Double-click a knob to reset it. Dragging shows the exact value.
- Depth is defined in pitch, so a given Depth setting gives the same wobble at every Rate.
- Below about 0.3 Hz the maximum deviation tapers (at 0.1 Hz full depth gives about ±33 cents). A delay-line vibrato would otherwise need an unreasonably long delay.
- The plug-in reports **31 ms of latency** (1488 samples at 48 kHz) so hosts can compensate. Bypassing keeps the same delay, so toggling it never clicks or shifts timing.
- Mono and stereo.

## Installing

`prebuilt/linux-x86_64/Reel Vibrato.vst3` is a Linux x86-64 build. Copy the whole `.vst3` folder to `~/.vst3/`.

For **Windows** and **macOS** you need to build it (a few minutes, see below). The included GitHub Actions workflow does it for you.

| OS | Copy the built `Reel Vibrato.vst3` to |
|---|---|
| Windows | `C:\Program Files\Common Files\VST3\` |
| macOS | `~/Library/Audio/Plug-Ins/VST3/` |
| Linux | `~/.vst3/` |

## Building

Needs CMake 3.22+ and a C++17 compiler. JUCE 8.0.4 is downloaded automatically.

```
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

The plug-in appears in `build/ReelVibrato_artefacts/Release/VST3/`. Add `-DRV_COPY_AFTER_BUILD=ON` to install it automatically.

Linux build dependencies (Debian/Ubuntu): `libasound2-dev libx11-dev libxcomposite-dev libxcursor-dev libxext-dev libxinerama-dev libxrandr-dev libxrender-dev libfreetype-dev libfontconfig1-dev libgl1-mesa-dev`.

**No build tools?** Push this folder to GitHub. `.github/workflows/build.yml` builds Windows, macOS (universal) and Linux VST3s; download them from the run's *Artifacts*. Note that macOS hosts may require the plug-in to be code-signed or the quarantine flag removed (`xattr -dr com.apple.quarantine "Reel Vibrato.vst3"`).

## Project layout

- `Source/VibratoEngine.h`: the DSP (sine-modulated delay line, cubic interpolation)
- `Source/PluginProcessor.*`: parameters, bypass, state
- `Source/PluginEditor.*`: the GUI (spinning reels, filmstrip knobs, lamp)
- `Assets/`: artwork; `tools/make_assets.py` regenerates it (numpy, scipy, Pillow)
- `Tests/`: standalone DSP test (`engine_test.cpp` + `analyse_engine.py`)

## Licence note

Built with [JUCE](https://juce.com), which is AGPLv3 or commercial. Distributing this plug-in publicly means complying with AGPLv3 (publish source) or buying a JUCE licence. Personal use is unaffected.
"# ReelVibrato" 
