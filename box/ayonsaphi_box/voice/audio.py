"""Local speech loop: microphone -> Vosk (French STT) -> Assistant -> Piper (TTS).

Optional dependencies, only on the Raspberry Pi:
    pip install vosk sounddevice
    Piper binary + a French voice, e.g. fr_FR-siwis-medium.onnx

Nothing here leaves the box: audio is processed locally.
"""

from __future__ import annotations

import json
import logging
import queue
import shutil
import subprocess

log = logging.getLogger(__name__)

WAKE_WORDS = ("ayonsa", "ayonsaphi", "box")


def speak(text: str, piper_model: str, piper_bin: str = "piper") -> None:
    if not shutil.which(piper_bin) or not shutil.which("aplay"):
        print(f"[TTS] {text}")
        return
    piper = subprocess.Popen([piper_bin, "--model", piper_model, "--output-raw"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    aplay = subprocess.Popen(["aplay", "-r", "22050", "-f", "S16_LE", "-t", "raw", "-q"], stdin=piper.stdout)
    piper.stdin.write(text.encode())
    piper.stdin.close()
    aplay.wait()


def listen_forever(assistant, vosk_model_path: str, piper_model: str, samplerate: int = 16000) -> None:
    import sounddevice as sd
    from vosk import KaldiRecognizer, Model

    rec = KaldiRecognizer(Model(vosk_model_path), samplerate)
    audio: queue.Queue[bytes] = queue.Queue()

    def callback(indata, frames, time_info, status):
        audio.put(bytes(indata))

    with sd.RawInputStream(samplerate=samplerate, blocksize=8000, dtype="int16", channels=1, callback=callback):
        log.info("voice assistant listening (wake words: %s)", ", ".join(WAKE_WORDS))
        while True:
            if rec.AcceptWaveform(audio.get()):
                text = json.loads(rec.Result()).get("text", "")
                if not text:
                    continue
                words = text.split()
                if words and words[0] in WAKE_WORDS:
                    question = " ".join(words[1:]) or "état de la connexion"
                    reply = assistant.answer(question)["answer"]
                    log.info("Q: %s | A: %s", question, reply)
                    speak(reply, piper_model)
