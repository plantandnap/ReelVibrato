#pragma once

#include <juce_gui_basics/juce_gui_basics.h>

#include "GeneratedLayout.h"
#include "PluginProcessor.h"

//==============================================================================
/** Draws one frame of a filmstrip image for rotary sliders (knob lit correctly at every angle). */
class FilmstripKnobLookAndFeel : public juce::LookAndFeel_V4
{
public:
    explicit FilmstripKnobLookAndFeel (juce::Image strip);

    void drawRotarySlider (juce::Graphics&, int x, int y, int width, int height,
                           float sliderPosProportional, float rotaryStartAngle, float rotaryEndAngle,
                           juce::Slider&) override;

    juce::Font getSliderPopupFont (juce::Slider&) override;

private:
    juce::Image filmstrip;
};

//==============================================================================
/** A reel that spins at a fixed angular velocity, with a static highlight layer on top. */
class ReelView : public juce::Component
{
public:
    ReelView (juce::Image reelImage, juce::Image overlayImage);

    /** Angle in radians, clockwise positive (JUCE convention). */
    void setAngle (float newAngle)
    {
        if (std::abs (newAngle - angle) > 1.0e-5f)
        {
            angle = newAngle;
            repaint();
        }
    }

    void paint (juce::Graphics&) override;

private:
    juce::Image reel, overlay;
    float angle = 0.0f;
};

//==============================================================================
/** Power lamp: an "off" jewel with the lit jewel + glow faded over it. */
class LampView : public juce::Component
{
public:
    LampView (juce::Image offImage, juce::Image onImage);

    void setBrightness (float newBrightness)
    {
        if (std::abs (newBrightness - brightness) > 0.002f)
        {
            brightness = newBrightness;
            repaint();
        }
    }

    void paint (juce::Graphics&) override;

private:
    juce::Image lampOff, lampOn;
    float brightness = 0.0f;
};

//==============================================================================
class ReelVibratoAudioProcessorEditor : public juce::AudioProcessorEditor,
                                        private juce::Timer
{
public:
    explicit ReelVibratoAudioProcessorEditor (ReelVibratoAudioProcessor&);
    ~ReelVibratoAudioProcessorEditor() override;

    void paint (juce::Graphics&) override;
    void resized() override;

private:
    void timerCallback() override;
    void configureKnob (juce::Slider&, const char* parameterId, const juce::String& title, const juce::String& description);

    ReelVibratoAudioProcessor& audioProcessor;

    juce::Image background;
    FilmstripKnobLookAndFeel knobLookAndFeel;

    ReelView leftReel, rightReel;
    LampView lamp;

    juce::Slider rateSlider, depthSlider;
    juce::AudioProcessorValueTreeState::SliderAttachment rateAttachment, depthAttachment;

    // animation state (UI thread only)
    double lastTickMs = 0.0;
    float spin = 0.0f;          // 0 = stopped, 1 = full running speed
    float leftAngle = 0.0f;     // radians
    float rightAngle = 0.0f;
    float lampLevel = 0.0f;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (ReelVibratoAudioProcessorEditor)
};
