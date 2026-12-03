#include "PluginProcessor.h"
#include "PluginEditor.h"

//==============================================================================
juce::AudioProcessorValueTreeState::ParameterLayout ReelVibratoAudioProcessor::createParameterLayout()
{
    using namespace juce;

    // 0.1 Hz (slow, drifting sway) ... 25 Hz (fast wobble).  Skewed so the middle of the knob is ~3 Hz.
    NormalisableRange<float> rateRange (0.1f, 25.0f);
    rateRange.setSkewForCentre (3.0f);

    AudioProcessorValueTreeState::ParameterLayout layout;

    layout.add (std::make_unique<AudioParameterFloat> (
        ParameterID { rateId, 1 }, "Rate", rateRange, 5.0f,
        AudioParameterFloatAttributes()
            .withStringFromValueFunction ([] (float v, int) { return String (v, v < 10.0f ? 2 : 1) + " Hz"; })
            .withValueFromStringFunction ([] (const String& s) { return jlimit (0.1f, 25.0f, s.getFloatValue()); })));

    layout.add (std::make_unique<AudioParameterFloat> (
        ParameterID { depthId, 1 }, "Depth", NormalisableRange<float> (0.0f, 1.0f), 0.30f,
        AudioParameterFloatAttributes()
            .withStringFromValueFunction ([] (float v, int) { return String (roundToInt (v * 100.0f)) + " %"; })
            .withValueFromStringFunction ([] (const String& s) { return jlimit (0.0f, 1.0f, s.getFloatValue() / 100.0f); })));

    layout.add (std::make_unique<AudioParameterBool> (ParameterID { bypassId, 1 }, "Bypass", false));

    return layout;
}

//==============================================================================
ReelVibratoAudioProcessor::ReelVibratoAudioProcessor()
    : AudioProcessor (BusesProperties()
                          .withInput  ("Input",  juce::AudioChannelSet::stereo(), true)
                          .withOutput ("Output", juce::AudioChannelSet::stereo(), true)),
      apvts (*this, nullptr, "STATE", createParameterLayout())
{
    rateParam   = apvts.getRawParameterValue (rateId);
    depthParam  = apvts.getRawParameterValue (depthId);
    bypassParam = dynamic_cast<juce::AudioParameterBool*> (apvts.getParameter (bypassId));

    jassert (rateParam != nullptr && depthParam != nullptr && bypassParam != nullptr);
}

//==============================================================================
bool ReelVibratoAudioProcessor::isBusesLayoutSupported (const BusesLayout& layouts) const
{
    const auto& out = layouts.getMainOutputChannelSet();

    if (out != juce::AudioChannelSet::mono() && out != juce::AudioChannelSet::stereo())
        return false;

    return out == layouts.getMainInputChannelSet();
}

void ReelVibratoAudioProcessor::prepareToPlay (double sampleRate, int)
{
    const int channels = juce::jmax (1, juce::jmax (getTotalNumInputChannels(), getTotalNumOutputChannels()));
    engine.prepare (sampleRate, channels);
    setLatencySamples (engine.getLatencySamples());
}

void ReelVibratoAudioProcessor::processInternal (juce::AudioBuffer<float>& buffer)
{
    juce::ScopedNoDenormals noDenormals;

    const int numSamples = buffer.getNumSamples();
    const int numIn      = getTotalNumInputChannels();

    for (int ch = numIn; ch < getTotalNumOutputChannels(); ++ch)
        buffer.clear (ch, 0, numSamples);

    // In bypass the engine keeps running with its wet path faded out, so the signal is still delayed
    // by exactly the reported latency (keeps it time-aligned) and switching never clicks.
    engine.process (buffer.getArrayOfWritePointers(),
                    juce::jmin (numIn, buffer.getNumChannels()),
                    numSamples,
                    rateParam->load(),
                    depthParam->load(),
                    isActive());
}

void ReelVibratoAudioProcessor::processBlock (juce::AudioBuffer<float>& buffer, juce::MidiBuffer&)
{
    processInternal (buffer);
}

void ReelVibratoAudioProcessor::processBlockBypassed (juce::AudioBuffer<float>& buffer, juce::MidiBuffer&)
{
    // Hosts that bypass through the parameter always call processBlock(); this covers any host or
    // wrapper that calls the bypassed entry point directly.  isActive() reflects the parameter.
    processInternal (buffer);
}

//==============================================================================
juce::AudioProcessorEditor* ReelVibratoAudioProcessor::createEditor()
{
    return new ReelVibratoAudioProcessorEditor (*this);
}

void ReelVibratoAudioProcessor::getStateInformation (juce::MemoryBlock& destData)
{
    auto state = apvts.copyState();
    if (auto xml = state.createXml())
        copyXmlToBinary (*xml, destData);
}

void ReelVibratoAudioProcessor::setStateInformation (const void* data, int sizeInBytes)
{
    if (auto xml = getXmlFromBinary (data, sizeInBytes))
        if (xml->hasTagName (apvts.state.getType()))
            apvts.replaceState (juce::ValueTree::fromXml (*xml));
}

//==============================================================================
juce::AudioProcessor* JUCE_CALLTYPE createPluginFilter()
{
    return new ReelVibratoAudioProcessor();
}
