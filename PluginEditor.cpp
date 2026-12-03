#include "PluginEditor.h"

#include "BinaryData.h"   // generated from Assets/ by juce_add_binary_data

namespace
{
    juce::Image loadImage (const void* data, int size)
    {
        auto image = juce::ImageFileFormat::loadFrom (data, (size_t) size);
        jassert (image.isValid());
        return image;
    }

    // Reels turn at a constant speed (radians per second) whatever the knobs are doing.
    // Tape moves at one speed, so the nearly empty take-up reel turns faster than the full supply reel.
    constexpr float supplyReelSpeed  = 2.4f;
    constexpr float takeUpReelSpeed  = 3.6f;

    // How quickly the reels run up to speed / coast to a stop when the plug-in is engaged / bypassed.
    constexpr double spinUpSeconds   = 0.35;
    constexpr double spinDownSeconds = 0.90;
}

//==============================================================================
FilmstripKnobLookAndFeel::FilmstripKnobLookAndFeel (juce::Image strip) : filmstrip (std::move (strip))
{
    // value read-out bubble that appears while a knob is being dragged
    setColour (juce::BubbleComponent::backgroundColourId, juce::Colour (0xf0181614));
    setColour (juce::BubbleComponent::outlineColourId,    juce::Colour (0xffcfc6a6));
    setColour (juce::TooltipWindow::textColourId,         juce::Colour (0xffeee6c8));
}

void FilmstripKnobLookAndFeel::drawRotarySlider (juce::Graphics& g, int x, int y, int width, int height,
                                                 float sliderPos, float, float, juce::Slider&)
{
    const int frame = juce::jlimit (0, layout::knobFrames - 1,
                                    (int) std::lround (sliderPos * (float) (layout::knobFrames - 1)));
    const int fs = layout::knobFrameSize * layout::assetScale;

    g.setImageResamplingQuality (juce::Graphics::highResamplingQuality);
    g.drawImage (filmstrip, x, y, width, height, 0, frame * fs, fs, fs);
}

juce::Font FilmstripKnobLookAndFeel::getSliderPopupFont (juce::Slider&)
{
    return juce::Font (juce::FontOptions (15.0f, juce::Font::bold));
}

//==============================================================================
ReelView::ReelView (juce::Image reelImage, juce::Image overlayImage)
    : reel (std::move (reelImage)), overlay (std::move (overlayImage))
{
    setInterceptsMouseClicks (false, false);
}

void ReelView::paint (juce::Graphics& g)
{
    const float c = (float) layout::reelOuter;
    const float s = 1.0f / (float) layout::assetScale;

    g.setImageResamplingQuality (juce::Graphics::highResamplingQuality);

    g.drawImageTransformed (reel, juce::AffineTransform::scale (s).rotated (angle, c, c));
    g.drawImage (overlay, getLocalBounds().toFloat());   // highlights stay put while the reel turns
}

//==============================================================================
LampView::LampView (juce::Image offImage, juce::Image onImage)
    : lampOff (std::move (offImage)), lampOn (std::move (onImage))
{
    setInterceptsMouseClicks (false, false);
}

void LampView::paint (juce::Graphics& g)
{
    g.setImageResamplingQuality (juce::Graphics::highResamplingQuality);

    g.setOpacity (1.0f);
    g.drawImage (lampOff, getLocalBounds().toFloat());

    if (brightness > 0.001f)
    {
        g.setOpacity (juce::jlimit (0.0f, 1.0f, brightness));
        g.drawImage (lampOn, getLocalBounds().toFloat());
    }
}

//==============================================================================
ReelVibratoAudioProcessorEditor::ReelVibratoAudioProcessorEditor (ReelVibratoAudioProcessor& p)
    : AudioProcessorEditor (&p),
      audioProcessor (p),
      background (loadImage (BinaryData::background_jpg, BinaryData::background_jpgSize)),
      knobLookAndFeel (loadImage (BinaryData::knob_strip_png, BinaryData::knob_strip_pngSize)),
      leftReel  (loadImage (BinaryData::reel_left_png,  BinaryData::reel_left_pngSize),
                 loadImage (BinaryData::reel_overlay_png, BinaryData::reel_overlay_pngSize)),
      rightReel (loadImage (BinaryData::reel_right_png, BinaryData::reel_right_pngSize),
                 loadImage (BinaryData::reel_overlay_png, BinaryData::reel_overlay_pngSize)),
      lamp (loadImage (BinaryData::lamp_off_png, BinaryData::lamp_off_pngSize),
            loadImage (BinaryData::lamp_on_png,  BinaryData::lamp_on_pngSize)),
      rateAttachment  (p.apvts, ReelVibratoAudioProcessor::rateId,  rateSlider),
      depthAttachment (p.apvts, ReelVibratoAudioProcessor::depthId, depthSlider)
{
    addAndMakeVisible (leftReel);
    addAndMakeVisible (rightReel);
    addAndMakeVisible (lamp);

    configureKnob (rateSlider,  ReelVibratoAudioProcessor::rateId,  "Rate",  "Vibrato speed, from slow sway to fast wobble");
    configureKnob (depthSlider, ReelVibratoAudioProcessor::depthId, "Depth", "Amount of pitch modulation applied to the signal");

    setSize (layout::windowWidth, layout::windowHeight);
    setResizable (false, false);

    // start in the correct state so nothing flashes or spins up when the window opens
    const bool active = audioProcessor.isActive();
    spin = active ? 1.0f : 0.0f;
    lampLevel = active ? 1.0f : 0.0f;
    lamp.setBrightness (lampLevel);

    lastTickMs = juce::Time::getMillisecondCounterHiRes();
    startTimerHz (60);
}

ReelVibratoAudioProcessorEditor::~ReelVibratoAudioProcessorEditor()
{
    stopTimer();
    rateSlider.setLookAndFeel (nullptr);
    depthSlider.setLookAndFeel (nullptr);
}

void ReelVibratoAudioProcessorEditor::configureKnob (juce::Slider& s, const char* parameterId,
                                                     const juce::String& title, const juce::String& description)
{
    s.setLookAndFeel (&knobLookAndFeel);
    s.setSliderStyle (juce::Slider::RotaryVerticalDrag);
    s.setTextBoxStyle (juce::Slider::NoTextBox, false, 0, 0);
    s.setMouseDragSensitivity (220);
    s.setScrollWheelEnabled (true);
    s.setPopupDisplayEnabled (true, false, this);
    s.setTitle (title);
    s.setDescription (description);

    // double-click returns the knob to the parameter's default
    if (auto* param = audioProcessor.apvts.getParameter (parameterId))
        s.setDoubleClickReturnValue (true, param->convertFrom0to1 (param->getDefaultValue()));

    addAndMakeVisible (s);
}

//==============================================================================
void ReelVibratoAudioProcessorEditor::paint (juce::Graphics& g)
{
    g.setImageResamplingQuality (juce::Graphics::highResamplingQuality);
    g.drawImage (background, getLocalBounds().toFloat());
}

void ReelVibratoAudioProcessorEditor::resized()
{
    const int reelSize = 2 * layout::reelOuter;
    leftReel.setBounds  (juce::Rectangle<int> (reelSize, reelSize).withCentre ({ layout::reelLeftX,  layout::reelLeftY  }));
    rightReel.setBounds (juce::Rectangle<int> (reelSize, reelSize).withCentre ({ layout::reelRightX, layout::reelRightY }));

    const juce::Rectangle<int> knob (layout::knobFrameSize, layout::knobFrameSize);
    rateSlider.setBounds  (knob.withCentre ({ layout::rateKnobX,  layout::rateKnobY  }));
    depthSlider.setBounds (knob.withCentre ({ layout::depthKnobX, layout::depthKnobY }));

    lamp.setBounds (juce::Rectangle<int> (layout::lampFrameSize, layout::lampFrameSize)
                        .withCentre ({ layout::lampX, layout::lampY }));
}

//==============================================================================
void ReelVibratoAudioProcessorEditor::timerCallback()
{
    const double now = juce::Time::getMillisecondCounterHiRes();
    const float dt = (float) juce::jlimit (0.0, 0.1, (now - lastTickMs) * 0.001);
    lastTickMs = now;

    const bool active = audioProcessor.isActive();

    // Power lamp: a filament-style warm-up / cool-down.
    const float lampTarget = active ? 1.0f : 0.0f;
    const float lampTau = active ? 0.07f : 0.12f;
    lampLevel += (lampTarget - lampLevel) * (1.0f - std::exp (-dt / lampTau));
    if (std::abs (lampTarget - lampLevel) < 0.003f)
        lampLevel = lampTarget;
    lamp.setBrightness (lampLevel);

    // Reels: constant speed while engaged; they ease up to speed and coast to a halt on bypass.
    // The knob settings deliberately play no part in this.
    const float spinTarget = active ? 1.0f : 0.0f;
    const float spinTau = (float) (active ? spinUpSeconds : spinDownSeconds);
    spin += (spinTarget - spin) * (1.0f - std::exp (-dt / spinTau));
    if (! active && spin < 0.004f)
        spin = 0.0f;
    else if (active && spin > 0.996f)
        spin = 1.0f;

    if (spin > 0.0f)
    {
        constexpr float twoPi = juce::MathConstants<float>::twoPi;

        // both reels turn anticlockwise in normal play (negative = anticlockwise in JUCE's y-down space)
        leftAngle  = std::fmod (leftAngle  - spin * supplyReelSpeed * dt, twoPi);
        rightAngle = std::fmod (rightAngle - spin * takeUpReelSpeed * dt, twoPi);

        leftReel.setAngle (leftAngle);
        rightReel.setAngle (rightAngle);
    }
}
