from __future__ import annotations

import threading
import time
from typing import List, Optional

import pyttsx3
from PySide6.QtCore import QThread, Signal


class TtsWorker(QThread):
    progress = Signal(int, int)
    state = Signal(str)
    finished = Signal()
    error = Signal(str)

    def __init__(
        self,
        chunks: List[str],
        start_index: int = 0,
        rate: int = 180,
        voice_id: str | None = None,
    ) -> None:
        super().__init__()
        self._chunks = chunks
        self._start_index = max(0, start_index)
        self._rate = rate
        self._voice_id = voice_id
        self._rate_lock = threading.Lock()
        self._voice_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._restart_event = threading.Event()
        self._engine: Optional[pyttsx3.Engine] = None
        self._current_utterance = ""
        self._utterance_started = threading.Event()
        self._utterance_finished = threading.Event()
        self._utterance_completed: Optional[bool] = None

    def set_rate(self, rate: int, restart_current: bool = False) -> None:
        with self._rate_lock:
            self._rate = rate
        if restart_current and self._engine:
            self._restart_event.set()
            self._engine.stop()

    def set_voice(self, voice_id: str | None, restart_current: bool = False) -> None:
        with self._voice_lock:
            self._voice_id = voice_id
        if restart_current and self._engine:
            self._restart_event.set()
            self._engine.stop()

    def pause(self) -> None:
        self._pause_event.set()
        self.state.emit("paused")
        if self._engine:
            self._engine.stop()

    def resume(self) -> None:
        self._pause_event.clear()
        self.state.emit("playing")

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.clear()
        if self._engine:
            self._engine.stop()

    def run(self) -> None:
        try:
            self._engine = pyttsx3.init()
            self._wire_events(self._engine)
            total = len(self._chunks)
            idx = self._start_index
            self.state.emit("playing")

            while idx < total:
                if self._stop_event.is_set():
                    break
                if self._pause_event.is_set():
                    self.msleep(120)
                    continue

                with self._rate_lock:
                    rate = self._rate
                with self._voice_lock:
                    voice_id = self._voice_id

                if self._engine is None:
                    self._engine = pyttsx3.init()
                    self._wire_events(self._engine)

                self._engine.setProperty("rate", rate)
                if voice_id:
                    self._engine.setProperty("voice", voice_id)

                chunk = self._chunks[idx]
                if not chunk.strip():
                    idx += 1
                    continue

                ok = self._speak_chunk(chunk, idx)

                if self._stop_event.is_set():
                    break
                if self._pause_event.is_set():
                    continue
                if self._restart_event.is_set():
                    self._restart_event.clear()
                    continue

                if not ok:
                    # Retry once with a fresh engine
                    try:
                        if self._engine:
                            self._engine.stop()
                    finally:
                        self._engine = None
                    self._engine = pyttsx3.init()
                    self._wire_events(self._engine)
                    self._engine.setProperty("rate", rate)
                    if voice_id:
                        self._engine.setProperty("voice", voice_id)

                    ok = self._speak_chunk(chunk, idx)

                    if self._stop_event.is_set() or self._pause_event.is_set():
                        continue
                    if self._restart_event.is_set():
                        self._restart_event.clear()
                        continue

                if not ok:
                    self.error.emit(
                        "TTS engine did not produce audio for this chunk. Check system voices."
                    )
                    break

                self.progress.emit(idx, total)
                idx += 1

            if self._engine:
                self._engine.stop()
            if not self._stop_event.is_set() and not self._pause_event.is_set():
                self.finished.emit()
        except Exception as exc:  # pragma: no cover - defensive
            self.error.emit(str(exc))
        finally:
            self._engine = None

    def _wire_events(self, engine: pyttsx3.Engine) -> None:
        def _on_start(name):
            if name == self._current_utterance:
                self._utterance_started.set()

        def _on_finish(name, completed):
            if name == self._current_utterance:
                self._utterance_completed = bool(completed)
                self._utterance_finished.set()

        engine.connect("started-utterance", _on_start)
        engine.connect("finished-utterance", _on_finish)

    def _speak_chunk(self, chunk: str, idx: int) -> bool:
        if not self._engine:
            return False

        self._current_utterance = f"utt-{idx}"
        self._utterance_started.clear()
        self._utterance_finished.clear()
        self._utterance_completed = None

        start_time = time.monotonic()
        self._engine.say(chunk, self._current_utterance)
        self._engine.runAndWait()
        duration = time.monotonic() - start_time

        if self._stop_event.is_set() or self._pause_event.is_set():
            return False

        started = self._utterance_started.is_set()
        completed = (
            self._utterance_completed
            if self._utterance_finished.is_set()
            else None
        )

        min_duration = 0.08 if len(chunk) <= 6 else 0.22
        if completed is False:
            return False
        if started:
            return True
        return duration >= min_duration
