'''
Project Lyra Voice Assistant

Author: Brian Bluebaugh

Description: Voice Assitant that is designed to provide a digital companion.

Version: 0.1

date: 08/23/2025
'''
# imports
import os
import struct
import pyaudio
import speech_recognition as sr
import numpy as np
import simpleaudio as sa
from TTS.api import TTS
import ollama
from openwakeword.model import Model
import openwakeword
import torch, torchcodec

# --- 1. CONFIGURATION ---
# Add voice sample path for xtts-v2 custom voice
VOICE_SAMPLE_PATH = "./voice_samples/hailey_voice.wav"
# Add the path to your custom wake word model
CUSTOM_WAKE_WORD_PATH = "./openwakeword_custom/leer-uh.onnx"
# Download the openwakeword embedding model and spectrogram for onnx framework
openwakeword.utils.download_models()

# Get device
device = "cuda" if torch.cuda.is_available() else "cpu"

print("Loading openWakeWord model...")
# pretrained models available at: https://github.com/dscripka/openWakeWord#pre-trained-models
#model_path = "./openwakeword_custom/leer-uh.tflite"
#oww = Model(wakeword_models=[model_path])
oww = Model(wakeword_models=[CUSTOM_WAKE_WORD_PATH], inference_framework="onnx")
print("openWakeWord model loaded.")

# XTTS model
print("Loading TTS model...")
# specify a gpu device device="cuda"
tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2", progress_bar=True).to(device)
print("XTTS-v2 model loaded.")

# Initialize the speech recognizer
recognizer = sr.Recognizer()
microphone = sr.Microphone()

# --- 2. HELPER FUNCTIONS ---

def listen_for_command():
    """Records audio from the microphone and transcribes it."""
    with microphone as source:
        print("Listening for the wake word...")
        recognizer.adjust_for_ambient_noise(source)
        try:
            audio = recognizer.listen(source, timeout=5, phrase_time_limit=10)
        except sr.WaitTimeoutError:
            print("Listening timed out. Please try again.")
            return None

    try:
        print("Transcribing...")
        command = recognizer.recognize_google(audio)
        print(f"You said: {command}")
        return command
    except sr.UnknownValueError:
        speak("Sorry, I didn't catch that. Could you please repeat?")
        return None
    except sr.RequestError as e:
        print(f"Could not request results; {e}")
        speak("Sorry, I'm having trouble connecting to the speech service.")
        return None
    
def get_ai_response(prompt):
    """Sends the prompt to the Gemini model and gets a response"""
    try:
        print("Getting response from AI...")
        # Make sure the model name here matches the one downloaded
        response = ollama.chat(
            model="mistral-nemo:12b",
            #model="gemma3n:e4b",
            messages=[{"role": "user", "content": prompt}]
        )
        return response['message']['content']
    except Exception as e:
        print(f"Error getting response from Ollama: {e}")
        return "I'm sorry, I'm having a bit of trouble thinking right now, make sure Ollama is running."

def speak(text):
    """Generates audio using XTTS-v2 and plays it directly."""
    try:
        print(f"Assistant: {text}")
        # Generate the audio waveform as a list of flaoting-point numbers
        wav_data = tts.tts(text=text, speaker_wav=VOICE_SAMPLE_PATH, language='en') # use custom voice path for the tts

        # Conver the list to a NumPy array and then to 16-bit integers
        audio_array = np.array(wav_data)
        audio_int16 = np.int16(audio_array * 32767).astype(np.int16)

        # Get the sample rate from the TTS model's configuration
        sample_rate = tts.synthesizer.output_sample_rate

        # Play the audio using simpleaudio
        play_obj = sa.play_buffer(audio_int16, 1, 2, sample_rate) # (buffer, num_channels, bytes_per_sample, sample_rate)
        play_obj.wait_done() # Wait for the audio to finish playing

    except FileNotFoundError:
        print(f"Error: The voice sample file was not found at '{VOICE_SAMPLE_PATH}'")
        print("Please make sure the file exists and the path is correct.")
    except Exception as e:
        print(f"Error generating audio: {e}")
    
# --- 3. MAIN LOOP ---
def run_assistant():
    """The main function that runs the voice assistant loop."""
    # Setup the audio stream for openWakeWord
    CHUNK = 1280 # the frame size that openWakeWord expects
    RATE = 16000
    CHANNELS = 1
    FORMAT = pyaudio.paInt16

    pa = pyaudio.PyAudio()
    audio_stream = pa.open(
        rate = RATE,
        channels=CHANNELS,
        format=FORMAT,
        input=True,
        frames_per_buffer=CHUNK
    )

    print("Vocie Assistant is running... Say 'hey lyra', or 'lyra' to start.")

    try:
        while True:
            # Read a chunk of audio
            audio_chunk = audio_stream.read(CHUNK)

            # Convert the audio chunk to a NumPy array
            audio_array = np.frombuffer(audio_chunk, dtype=np.int16)

            # Feed the audio to openWakeWord
            prediction = oww.predict(audio_array)
            
            # Check the prediction score for our wake word
            # Can adjust the threshold (0.5) for sensitivity
            if prediction["leer-uh"] > 0.5:
                #print(f"Wake word 'Hey Lyra' detected!")
                #oww.reset() # reset the model's state to prevent immediate re-triggering
                #speak("Yes?")

                command = listen_for_command()
                
                if command:
                    ai_response = get_ai_response(command)
                    speak(ai_response)
                print("Returning to wake word listening mode.")

    except KeyboardInterrupt:
        print("Stopping assistant.")
    finally:
        if audio_stream.is_active():
            audio_stream.stop_stream()
        audio_stream.close()
        pa.terminate()

if __name__ == "__main__":
    run_assistant()