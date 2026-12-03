#pragma once

#include <juce_audio_processors/juce_audio_processors.h>

#include "VibratoEngine.h"

class ReelVibratoAudioProcessor : public juce::AudioProcessor
{
public:
    ReelVibratoAudioProcessor();
    ~ReelVibratoAudioProcessor() override = default;

    //==============================================================================
    void prepareToPlay (double sampleRate, int samplesPerBlock) override;
    void releaseResources() override {}
    bool isBusesLayoutSupported (const BusesLayout& layouts) const override;

    using juce::AudioProcessor::processBlock;
    using juce::AudioProcessor::processBlockBypassed;
    void processBlock (juce::AudioBuffer<float>&, juce::MidiBuffer&) override;
    void processBlockBypassed (juce::AudioBuffer<float>&, juce::MidiBuffer&) override;

    //==============================================================================
    juce::AudioProcessorEditor* createEditor() override;
    bool hasEditor() const override { return true; }

    //==============================================================================
    const juce::String getName() const override { return JucePlugin_Name; }
    bool acceptsMidi() const override  { return false; }
    bool producesMidi() const override { return false; }
    bool isMidiEffect() const override { return false; }
    double getTailLengthSeconds() const override { return rv::VibratoEngine::centreDelaySeconds; }

    int getNumPrograms() override                              { return 1; }
    int getCurrentProgram() override                           { return 0; }
    void setCurrentProgram (int) override                      {}
    const juce::String getProgramName (int) override           { return {}; }
    void changeProgramName (int, const juce::String&) override {}

    void getStateInformation (juce::MemoryBlock& destData) override;
    void setStateInformation (const void* data, int sizeInBytes) override;

    // The bypass parameter is exposed to the host as its bypass switch (VST3 "kIsBypass").
    juce::AudioProcessorParameter* getBypassParameter() const override { return bypassParam; }

    /** True while the effect is engaged, false while bypassed. Safe to call from any thread. */
    bool isActive() const noexcept { return bypassParam != nullptr && ! bypassParam->get(); }

    //==============================================================================
    static constexpr const char* rateId   = "rate";
    static constexpr const char* depthId  = "depth";
    static constexpr const char* bypassId = "bypass";

    juce::AudioProcessorValueTreeState apvts;

private:
    static juce::AudioProcessorValueTreeState::ParameterLayout createParameterLayout();
    void processInternal (juce::AudioBuffer<float>& buffer);

    rv::VibratoEngine engine;

    std::atomic<float>* rateParam  = nullptr;   // Hz
    std::atomic<float>* depthParam = nullptr;   // 0..1
    juce::AudioParameterBool* bypassParam = nullptr;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (ReelVibratoAudioProcessor)
};
