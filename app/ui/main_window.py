from __future__ import annotations

import asyncio
import html
import re
import tempfile
import time
from pathlib import Path
from typing import Optional, Tuple

import pyttsx3
from PySide6.QtCore import QSettings, Qt, QTimer, QTime, QThread, QUrl, Signal
from PySide6.QtGui import QIcon, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QTextEdit,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from services.pdf_reader import extract_pdf_text
from state.app_state import AppState
from utils.text_chunker import build_chunks_from_pages

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

    QT_MULTIMEDIA_AVAILABLE = True
except Exception:
    QAudioOutput = None  # type: ignore[assignment]
    QMediaPlayer = None  # type: ignore[assignment]
    QT_MULTIMEDIA_AVAILABLE = False

try:
    import edge_tts

    EDGE_TTS_AVAILABLE = True
except Exception:
    edge_tts = None  # type: ignore[assignment]
    EDGE_TTS_AVAILABLE = False

CJK_CHARS_PER_MIN_AT_1X = 240.0
LATIN_WORDS_PER_MIN_AT_1X = 170.0
MIN_SPEED = 0.5
MAX_SPEED = 3.0
ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "app_icon.png"


class EdgeVoicesWorker(QThread):
    ready = Signal(list)
    error = Signal(str)

    def run(self) -> None:
        if not EDGE_TTS_AVAILABLE:
            self.error.emit("edge-tts is not installed.")
            return
        try:
            voices = asyncio.run(edge_tts.list_voices())
            self.ready.emit(voices)
        except Exception as exc:  # pragma: no cover
            self.error.emit(str(exc))


class EdgeTtsWorker(QThread):
    ready = Signal(int, int, str)
    error = Signal(int, int, str)

    def __init__(
        self,
        text: str,
        voice: str,
        rate_percent: int,
        output_path: Path,
        index: int,
        request_id: int,
    ) -> None:
        super().__init__()
        self._text = text
        self._voice = voice
        self._rate_percent = rate_percent
        self._output_path = output_path
        self._index = index
        self._request_id = request_id

    def run(self) -> None:
        if not EDGE_TTS_AVAILABLE:
            self.error.emit(self._index, self._request_id, "edge-tts is not installed.")
            return
        try:
            rate = f"{self._rate_percent:+d}%"
            communicate = edge_tts.Communicate(self._text, self._voice, rate=rate)
            asyncio.run(communicate.save(str(self._output_path)))
            self.ready.emit(self._index, self._request_id, str(self._output_path))
        except Exception as exc:  # pragma: no cover
            self.error.emit(self._index, self._request_id, str(exc))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PDF Reader TTS")
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.resize(980, 720)

        self.state = AppState()
        self.engine = pyttsx3.init()
        self.edge_player = QMediaPlayer() if QT_MULTIMEDIA_AVAILABLE else None
        self.edge_audio = QAudioOutput() if QT_MULTIMEDIA_AVAILABLE else None
        if self.edge_player and self.edge_audio:
            self.edge_player.setAudioOutput(self.edge_audio)

        self.edge_voice_worker: Optional[EdgeVoicesWorker] = None
        self.edge_voices_loaded = False
        self.edge_request_id = 0
        self.edge_cache: dict[int, Path] = {}
        self.edge_pending: set[int] = set()
        self.edge_workers: dict[tuple[int, int], EdgeTtsWorker] = {}

        self.is_playing = False
        self.loop_running = False
        self.current_utterance_id: Optional[str] = None
        self.user_stop_requested = False

        self.settings = QSettings("pdf-reader", "pdf-tts-desktop")
        self.cjk_rate_base = CJK_CHARS_PER_MIN_AT_1X
        self.latin_rate_base = LATIN_WORDS_PER_MIN_AT_1X
        self.pause_after_seconds = 0.0
        self.pause_start_ts: Optional[float] = None

        self.tts_timer = QTimer(self)
        self.tts_timer.setInterval(30)
        self.tts_timer.timeout.connect(self._on_tts_tick)

        self.pause_timer = QTimer(self)
        self.pause_timer.setSingleShot(True)
        self.pause_timer.timeout.connect(self._on_pause_timer)

        self.remaining_timer = QTimer(self)
        self.remaining_timer.setInterval(500)
        self.remaining_timer.timeout.connect(self._update_remaining_label)
        self.remaining_timer.start()

        self._build_ui()
        self._load_voices()
        self._wire_events()
        self._load_settings()

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)

        file_row = QHBoxLayout()
        self.open_button = QPushButton("Open PDF")
        self.path_field = QLineEdit()
        self.path_field.setReadOnly(True)
        file_row.addWidget(self.open_button)
        file_row.addWidget(self.path_field)

        self.text_view = QTextEdit()
        self.text_view.setReadOnly(True)
        self.text_view.setLineWrapMode(QTextEdit.WidgetWidth)
        self.text_view.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)

        controls_top = QHBoxLayout()
        self.play_button = QPushButton("Play")
        self.pause_button = QPushButton("Pause")
        self.stop_button = QPushButton("Stop")

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("Local (System)", "local")
        self.engine_combo.addItem("Edge (Online)", "edge")

        self.voice_combo = QComboBox()

        self.speed_label = QLabel("1.0x")
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(int(MIN_SPEED * 100), int(MAX_SPEED * 100))
        self.speed_slider.setValue(100)
        self.speed_slider.setSingleStep(5)
        self.speed_slider.setPageStep(10)

        controls_top.addWidget(self.play_button)
        controls_top.addWidget(self.pause_button)
        controls_top.addWidget(self.stop_button)
        controls_top.addSpacing(12)
        controls_top.addWidget(QLabel("Engine"))
        controls_top.addWidget(self.engine_combo)
        controls_top.addSpacing(8)
        controls_top.addWidget(QLabel("Voice"))
        controls_top.addWidget(self.voice_combo)
        controls_top.addSpacing(12)
        controls_top.addWidget(QLabel("Speed"))
        controls_top.addWidget(self.speed_slider, stretch=1)
        controls_top.addWidget(self.speed_label)

        controls_bottom = QHBoxLayout()
        self.target_time_field = QLineEdit()
        self.target_time_field.setPlaceholderText("00:05:00")
        self.target_time_field.setReadOnly(True)
        self.target_time_field.setFixedWidth(110)
        self.target_button = QPushButton("Set Time")

        self.pause_time_field = QLineEdit()
        self.pause_time_field.setPlaceholderText("00:00:00")
        self.pause_time_field.setReadOnly(True)
        self.pause_time_field.setFixedWidth(110)
        self.pause_button_time = QPushButton("Set Pause")

        controls_bottom.addWidget(QLabel("Target"))
        controls_bottom.addWidget(self.target_time_field)
        controls_bottom.addWidget(self.target_button)
        controls_bottom.addSpacing(12)
        controls_bottom.addWidget(QLabel("Pause"))
        controls_bottom.addWidget(self.pause_time_field)
        controls_bottom.addWidget(self.pause_button_time)
        controls_bottom.addStretch(1)

        status_row = QHBoxLayout()
        self.status_label = QLabel("Ready")
        self.remaining_label = QLabel("Remaining: --")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        status_row.addWidget(self.remaining_label)

        layout.addLayout(file_row)
        layout.addWidget(self.text_view, stretch=1)
        layout.addLayout(controls_top)
        layout.addLayout(controls_bottom)
        layout.addLayout(status_row)

        self.setCentralWidget(root)

        self.open_button.clicked.connect(self.open_pdf)
        self.play_button.clicked.connect(self.start_playback)
        self.pause_button.clicked.connect(self.toggle_pause)
        self.stop_button.clicked.connect(self.stop_playback)
        self.speed_slider.valueChanged.connect(self.update_speed)
        self.voice_combo.currentIndexChanged.connect(self.update_voice)
        self.engine_combo.currentIndexChanged.connect(self.on_engine_changed)
        self.target_button.clicked.connect(self.open_target_dialog)
        self.pause_button_time.clicked.connect(self.open_pause_dialog)

    def _load_voices(self) -> None:
        self._load_local_voices()

    def _load_local_voices(self) -> None:
        try:
            voices = self.engine.getProperty("voices") or []
            self.voice_combo.clear()
            self.voice_combo.addItem("System Default", None)
            for voice in voices:
                label = voice.name
                self.voice_combo.addItem(label, voice.id)
        except Exception:
            self.voice_combo.clear()
            self.voice_combo.addItem("System Default", None)

    def _load_edge_voices_async(self) -> None:
        if not EDGE_TTS_AVAILABLE:
            QMessageBox.information(
                self,
                "Edge Voices",
                "edge-tts is not installed. Install it to use Edge voices.",
            )
            return
        if not QT_MULTIMEDIA_AVAILABLE:
            QMessageBox.information(
                self,
                "Edge Voices",
                "Qt Multimedia is missing. Edge voices require audio playback support.",
            )
            return

        if self.edge_voices_loaded:
            return

        self.voice_combo.clear()
        self.voice_combo.addItem("Loading voices...", None)
        self.edge_voice_worker = EdgeVoicesWorker()
        self.edge_voice_worker.ready.connect(self._on_edge_voices_ready)
        self.edge_voice_worker.error.connect(self._on_edge_voices_error)
        self.edge_voice_worker.start()

    def _on_edge_voices_ready(self, voices: list) -> None:
        self.edge_voices_loaded = True
        self.voice_combo.clear()
        self.voice_combo.addItem("Edge Default", "")

        filtered = []
        for voice in voices:
            locale = voice.get("Locale", "")
            if locale.startswith("zh") or locale.startswith("en"):
                filtered.append(voice)

        filtered.sort(key=lambda v: (v.get("Locale", ""), v.get("ShortName", "")))
        for voice in filtered:
            short = voice.get("ShortName", "")
            locale = voice.get("Locale", "")
            gender = voice.get("Gender", "")
            label = f"{short} ({locale}, {gender})".strip()
            self.voice_combo.addItem(label, short)

        if self.state.edge_voice_id:
            index = self.voice_combo.findData(self.state.edge_voice_id)
            if index >= 0:
                self.voice_combo.setCurrentIndex(index)

    def _on_edge_voices_error(self, message: str) -> None:
        QMessageBox.warning(self, "Edge Voices", message)
        self.voice_combo.clear()
        self.voice_combo.addItem("Edge Default", "")

    def _load_settings(self) -> None:
        speed = _parse_float(self.settings.value("speed", 1.0), 1.0)
        self.speed_slider.setValue(int(max(MIN_SPEED, min(MAX_SPEED, speed)) * 100))

        saved_engine = self.settings.value("engine_mode", "local")
        engine_index = self.engine_combo.findData(saved_engine)
        if engine_index >= 0:
            self.engine_combo.setCurrentIndex(engine_index)

        saved_voice = self.settings.value("voice_id", "")
        if saved_voice:
            index = self.voice_combo.findData(saved_voice)
            if index >= 0:
                self.voice_combo.setCurrentIndex(index)

        self.state.edge_voice_id = self.settings.value("edge_voice_id", "") or None

        self.cjk_rate_base = _parse_float(
            self.settings.value("cjk_rate", CJK_CHARS_PER_MIN_AT_1X),
            CJK_CHARS_PER_MIN_AT_1X,
        )
        self.latin_rate_base = _parse_float(
            self.settings.value("latin_rate", LATIN_WORDS_PER_MIN_AT_1X),
            LATIN_WORDS_PER_MIN_AT_1X,
        )

        saved_target = self.settings.value("target_time", "")
        if isinstance(saved_target, str) and saved_target:
            self.target_time_field.setText(saved_target)

        self.pause_after_seconds = _parse_float(
            self.settings.value("pause_seconds", 0.0),
            0.0,
        )
        saved_pause = self.settings.value("pause_time", "")
        if isinstance(saved_pause, str) and saved_pause:
            self.pause_time_field.setText(saved_pause)

    def _save_settings(self) -> None:
        self.settings.setValue("engine_mode", self.engine_combo.currentData())
        self.settings.setValue("speed", self.state.speed)
        self.settings.setValue("voice_id", self.state.voice_id or "")
        self.settings.setValue("edge_voice_id", self.state.edge_voice_id or "")
        self.settings.setValue("cjk_rate", self.cjk_rate_base)
        self.settings.setValue("latin_rate", self.latin_rate_base)
        self.settings.setValue("target_time", self.target_time_field.text().strip())
        self.settings.setValue("pause_seconds", self.pause_after_seconds)
        self.settings.setValue("pause_time", self.pause_time_field.text().strip())

    def _wire_events(self) -> None:
        def on_finished(name, completed):
            if name != self.current_utterance_id:
                return
            if not completed:
                return
            self.state.current_chunk_index += 1
            self._update_progress()
            QTimer.singleShot(0, self._speak_next)

        self.engine.connect("finished-utterance", on_finished)

        if self.edge_player:
            self.edge_player.mediaStatusChanged.connect(self._on_edge_media_status)

    def _on_edge_media_status(self, status) -> None:
        if not self.is_playing:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.state.current_chunk_index += 1
            self._update_progress()
            QTimer.singleShot(0, self._speak_next)

    def _on_tts_tick(self) -> None:
        if not self.loop_running:
            return
        try:
            self.engine.iterate()
        except RuntimeError:
            pass

    def _ensure_loop(self) -> None:
        if self.loop_running:
            return
        self.engine.startLoop(False)
        self.loop_running = True
        self.tts_timer.start()

    def _arm_pause_timer(self) -> None:
        self.pause_timer.stop()
        self.pause_start_ts = None
        if self.pause_after_seconds > 0:
            self.pause_start_ts = time.monotonic()
            self.pause_timer.start(int(self.pause_after_seconds * 1000))

    def _clear_pause_timer(self) -> None:
        self.pause_timer.stop()
        self.pause_start_ts = None

    def _on_pause_timer(self) -> None:
        if not self.is_playing:
            return
        self.is_playing = False
        self._pause_current_playback()
        self.status_label.setText("Paused (timer)")
        self._update_remaining_label()

    def _pause_current_playback(self) -> None:
        if self.engine_combo.currentData() == "edge" and self.edge_player:
            self.edge_player.pause()
        else:
            self.engine.stop()
        self._clear_pause_timer()

    def _stop_edge(self) -> None:
        if self.edge_player:
            self.edge_player.stop()

    def _reset_edge_cache(self) -> None:
        self.edge_request_id += 1
        self.edge_cache.clear()
        self.edge_pending.clear()

    def on_engine_changed(self) -> None:
        self.stop_playback()
        mode = self.engine_combo.currentData()
        if mode == "edge":
            if not EDGE_TTS_AVAILABLE or not QT_MULTIMEDIA_AVAILABLE:
                QMessageBox.information(
                    self,
                    "Edge Voices",
                    "Edge voices are unavailable. Install edge-tts and ensure Qt Multimedia is present.",
                )
                index = self.engine_combo.findData("local")
                if index >= 0:
                    self.engine_combo.setCurrentIndex(index)
                return
            self._load_edge_voices_async()
        else:
            self._load_local_voices()
        self._save_settings()

    def open_pdf(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Open PDF", "", "PDF Files (*.pdf)"
        )
        if not file_path:
            return

        self.stop_playback()
        self.status_label.setText("Loading PDF...")

        try:
            result = extract_pdf_text(file_path)
        except Exception as exc:
            QMessageBox.critical(self, "PDF Error", f"Failed to open PDF: {exc}")
            self.status_label.setText("Failed to load PDF")
            return

        self.state.file_path = file_path
        self.state.pages = result.pages
        self.state.full_text = result.full_text
        self.state.chunks, self.state.chunk_pages = build_chunks_from_pages(result.pages)
        self.state.current_chunk_index = 0
        self.state.cjk_chars, self.state.latin_words = _count_text_units(result.full_text)
        self._reset_edge_cache()

        self.path_field.setText(file_path)
        if result.pages:
            self.text_view.setHtml(_render_pages_html(result.pages))
        else:
            self.text_view.setPlainText("(No text extracted)")
        self.text_view.moveCursor(QTextCursor.Start)

        if result.empty_pages:
            self.status_label.setText(
                f"Loaded with {len(result.empty_pages)} empty pages"
            )
        else:
            self.status_label.setText("Loaded")
        self._update_remaining_label()

    def start_playback(self) -> None:
        if not self.state.chunks:
            self.status_label.setText("No text to read")
            return

        if self.is_playing:
            return

        if self.engine_combo.currentData() == "edge" and self.edge_player:
            if self.edge_player.playbackState() == QMediaPlayer.PlaybackState.PausedState:
                self.is_playing = True
                self._arm_pause_timer()
                self.edge_player.play()
                return

        self.is_playing = True
        self.user_stop_requested = False
        self.status_label.setText("Playing")
        if self.engine_combo.currentData() == "local":
            self._ensure_loop()
        self._arm_pause_timer()
        self._speak_next()

    def _speak_next(self) -> None:
        if not self.is_playing:
            return
        if self.state.current_chunk_index >= len(self.state.chunks):
            self.is_playing = False
            self._clear_pause_timer()
            self.status_label.setText("Finished")
            self._update_remaining_label()
            return

        if self.engine_combo.currentData() == "edge":
            self._speak_next_edge()
        else:
            self._speak_next_local()

    def _speak_next_local(self) -> None:
        idx = self.state.current_chunk_index
        chunk = self.state.chunks[idx]
        rate = _rate_from_multiplier(self.state.speed)
        self.engine.setProperty("rate", rate)
        if self.state.voice_id:
            self.engine.setProperty("voice", self.state.voice_id)

        self.current_utterance_id = f"utt-{idx}"
        self.engine.say(chunk, self.current_utterance_id)

    def _speak_next_edge(self) -> None:
        if not EDGE_TTS_AVAILABLE or not QT_MULTIMEDIA_AVAILABLE:
            self.status_label.setText("Edge voices unavailable")
            self.is_playing = False
            return

        idx = self.state.current_chunk_index
        if idx in self.edge_cache:
            if not self.edge_player:
                return
            self.edge_player.setSource(QUrl.fromLocalFile(str(self.edge_cache[idx])))
            self.edge_player.play()
            self._edge_prepare(idx + 1)
            self._edge_prepare(idx + 2)
            return

        self._edge_prepare(idx)
        self._edge_prepare(idx + 1)
        self.status_label.setText("Buffering...")

    def _edge_prepare(self, index: int) -> None:
        if not EDGE_TTS_AVAILABLE or not QT_MULTIMEDIA_AVAILABLE:
            return
        if index >= len(self.state.chunks):
            return
        if index in self.edge_cache or index in self.edge_pending:
            return

        chunk = self.state.chunks[index]
        voice = self.state.edge_voice_id or ""
        if not voice:
            voice = "zh-CN-XiaoxiaoNeural"

        rate_percent = _edge_rate_from_multiplier(self.state.speed)
        tmp_dir = Path(tempfile.gettempdir())
        request_id = self.edge_request_id
        out_path = tmp_dir / f"edge_tts_{index}_{request_id}.mp3"

        self.edge_pending.add(index)
        worker = EdgeTtsWorker(
            chunk,
            voice,
            rate_percent,
            out_path,
            index=index,
            request_id=request_id,
        )
        key = (index, request_id)
        self.edge_workers[key] = worker
        worker.ready.connect(self._on_edge_audio_ready)
        worker.error.connect(self._on_edge_audio_error)
        worker.start()

    def _on_edge_audio_ready(self, index: int, request_id: int, path: str) -> None:
        self.edge_workers.pop((index, request_id), None)
        if request_id != self.edge_request_id:
            return
        self.edge_pending.discard(index)
        self.edge_cache[index] = Path(path)
        if not self.is_playing:
            return
        if index != self.state.current_chunk_index:
            return
        if not self.edge_player:
            return
        self.edge_player.setSource(QUrl.fromLocalFile(path))
        self.edge_player.play()
        self._edge_prepare(index + 1)
        self._edge_prepare(index + 2)

    def _on_edge_audio_error(self, index: int, request_id: int, message: str) -> None:
        self.edge_workers.pop((index, request_id), None)
        if request_id != self.edge_request_id:
            return
        self.edge_pending.discard(index)
        self.status_label.setText("Edge TTS error")
        QMessageBox.warning(self, "Edge TTS", message)
        self.is_playing = False

    def toggle_pause(self) -> None:
        if not self.is_playing:
            return
        self.is_playing = False
        self._pause_current_playback()
        self.status_label.setText("Paused")
        self._update_remaining_label()

    def stop_playback(self) -> None:
        if self.is_playing:
            self.user_stop_requested = True
        self.is_playing = False
        self.engine.stop()
        self._stop_edge()
        self._reset_edge_cache()
        self._clear_pause_timer()
        self.state.current_chunk_index = 0
        if self.state.chunks:
            self.status_label.setText("Stopped")
        self._update_remaining_label()

    def update_speed(self, value: int) -> None:
        multiplier = value / 100.0
        self.state.speed = multiplier
        self.speed_label.setText(f"{multiplier:.1f}x")
        self._save_settings()
        self._update_remaining_label()
        if self.engine_combo.currentData() == "edge":
            self._reset_edge_cache()
        if self.is_playing:
            if self.engine_combo.currentData() == "edge":
                self._stop_edge()
            else:
                self.engine.stop()
            QTimer.singleShot(0, self._speak_next)

    def update_voice(self) -> None:
        voice_id = self.voice_combo.currentData()
        if self.engine_combo.currentData() == "edge":
            self.state.edge_voice_id = voice_id or None
            self._reset_edge_cache()
        else:
            self.state.voice_id = voice_id or None
        self._save_settings()
        if self.is_playing:
            if self.engine_combo.currentData() == "edge":
                self._stop_edge()
            else:
                self.engine.stop()
            QTimer.singleShot(0, self._speak_next)

    def open_target_dialog(self) -> None:
        if not self.state.full_text:
            QMessageBox.information(self, "Target Time", "Load a PDF first.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Target Duration")
        layout = QVBoxLayout(dialog)

        time_edit = QTimeEdit(dialog)
        time_edit.setDisplayFormat("HH:mm:ss")
        initial_time = _parse_time(self.target_time_field.text())
        time_edit.setTime(initial_time or QTime(0, 5, 0))
        time_edit.setMinimumTime(QTime(0, 0, 10))

        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("中文 字/分钟 @1.0x"))
        cjk_input = QLineEdit(dialog)
        cjk_input.setFixedWidth(90)
        cjk_input.setText(f"{self.cjk_rate_base:.0f}")
        speed_row.addWidget(cjk_input)
        speed_row.addSpacing(16)
        speed_row.addWidget(QLabel("英文 词/分钟 @1.0x"))
        latin_input = QLineEdit(dialog)
        latin_input.setFixedWidth(90)
        latin_input.setText(f"{self.latin_rate_base:.0f}")
        speed_row.addWidget(latin_input)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        layout.addWidget(QLabel("Select target duration"))
        layout.addWidget(time_edit)
        layout.addLayout(speed_row)
        layout.addWidget(buttons)

        if dialog.exec() == QDialog.Accepted:
            qtime = time_edit.time()
            minutes = qtime.hour() * 60 + qtime.minute() + qtime.second() / 60.0
            if minutes <= 0:
                QMessageBox.warning(self, "Target Time", "Duration must be positive.")
                return

            self.cjk_rate_base = _parse_positive_float(
                cjk_input.text(),
                CJK_CHARS_PER_MIN_AT_1X,
            )
            self.latin_rate_base = _parse_positive_float(
                latin_input.text(),
                LATIN_WORDS_PER_MIN_AT_1X,
            )
            self.target_time_field.setText(qtime.toString("HH:mm:ss"))
            self._fit_to_minutes(minutes, self.cjk_rate_base, self.latin_rate_base)
            self._save_settings()

    def open_pause_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Pause Timer")
        layout = QVBoxLayout(dialog)

        time_edit = QTimeEdit(dialog)
        time_edit.setDisplayFormat("HH:mm:ss")
        initial_time = _parse_time(self.pause_time_field.text())
        time_edit.setTime(initial_time or QTime(0, 0, 0))

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        layout.addWidget(QLabel("Pause after"))
        layout.addWidget(time_edit)
        layout.addWidget(buttons)

        if dialog.exec() == QDialog.Accepted:
            qtime = time_edit.time()
            seconds = qtime.hour() * 3600 + qtime.minute() * 60 + qtime.second()
            self.pause_after_seconds = float(seconds)
            self.pause_time_field.setText(qtime.toString("HH:mm:ss"))
            self._save_settings()
            if self.is_playing:
                self._arm_pause_timer()
                self.status_label.setText("Pause timer set")
            self._update_remaining_label()

    def _fit_to_minutes(self, target_minutes: float, cjk_rate: float, latin_rate: float) -> None:
        estimated = _estimate_minutes(
            self.state.cjk_chars,
            self.state.latin_words,
            1.0,
            cjk_rate,
            latin_rate,
        )
        if estimated <= 0:
            QMessageBox.warning(self, "Target Time", "No readable text to estimate.")
            return
        required_speed = estimated / target_minutes
        if required_speed > MAX_SPEED:
            self.speed_slider.setValue(int(MAX_SPEED * 100))
            achievable = _estimate_minutes(
                self.state.cjk_chars,
                self.state.latin_words,
                MAX_SPEED,
                cjk_rate,
                latin_rate,
            )
            self.status_label.setText(
                f"Target too short. Max {MAX_SPEED:.1f}x gives ~{achievable:.1f} min"
            )
            self._update_remaining_label()
            return
        if required_speed < MIN_SPEED:
            required_speed = MIN_SPEED
        self.speed_slider.setValue(int(required_speed * 100))
        self.status_label.setText(
            f"Auto speed set to {required_speed:.1f}x for ~{target_minutes:.1f} min"
        )
        self._update_remaining_label()

    def _update_progress(self) -> None:
        page_index = _page_for_chunk(self.state.chunk_pages, self.state.current_chunk_index)
        total_pages = len(self.state.pages)
        total_chunks = len(self.state.chunks)
        if page_index is None or total_pages == 0:
            self.status_label.setText(
                f"Reading {self.state.current_chunk_index + 1}/{total_chunks}"
            )
        else:
            self.status_label.setText(
                f"Reading page {page_index + 1}/{total_pages} (chunk {self.state.current_chunk_index + 1}/{total_chunks})"
            )
        self._update_remaining_label()

    def _update_remaining_label(self) -> None:
        total_chunks = len(self.state.chunks)
        if self.pause_after_seconds > 0:
            if self.is_playing and self.pause_start_ts is not None:
                elapsed = max(0.0, time.monotonic() - self.pause_start_ts)
                remaining = max(0.0, self.pause_after_seconds - elapsed)
            else:
                remaining = self.pause_after_seconds
            self.remaining_label.setText(
                f"Remaining: {_format_seconds(remaining)} (pause)"
            )
            return

        if total_chunks == 0:
            self.remaining_label.setText("Remaining: --")
            return

        progress_ratio = min(1.0, max(0.0, self.state.current_chunk_index / total_chunks))
        total_minutes = _estimate_minutes(
            self.state.cjk_chars,
            self.state.latin_words,
            self.state.speed,
            self.cjk_rate_base,
            self.latin_rate_base,
        )
        remaining_minutes = max(0.0, total_minutes * (1.0 - progress_ratio))

        self.remaining_label.setText(
            f"Remaining: {_format_minutes(remaining_minutes)}"
        )

    def closeEvent(self, event) -> None:
        self.is_playing = False
        try:
            self.engine.stop()
        finally:
            if self.loop_running:
                try:
                    self.engine.endLoop()
                except RuntimeError:
                    pass
            self.tts_timer.stop()
        event.accept()


def _rate_from_multiplier(multiplier: float) -> int:
    multiplier = max(MIN_SPEED, min(MAX_SPEED, multiplier))
    return int(100 + (multiplier - MIN_SPEED) * (300 / (MAX_SPEED - MIN_SPEED)))


def _edge_rate_from_multiplier(multiplier: float) -> int:
    percent = int((multiplier - 1.0) * 100)
    return max(-50, min(200, percent))


def _page_for_chunk(chunk_pages: list[int], index: int) -> Optional[int]:
    if 0 <= index < len(chunk_pages):
        return chunk_pages[index]
    return None


def _render_pages_html(pages: list[str]) -> str:
    parts = []
    for i, text in enumerate(pages, start=1):
        header = (
            "<div style='margin:12px 0 6px; font-weight:600; color:#666;'>"
            f"Page {i}"
            "</div>"
        )
        body = (
            "<div style='white-space: pre-wrap; line-height:1.6;'>"
            f"{html.escape(text)}"
            "</div>"
        )
        parts.append(header + body)
    return "<html><body>" + "".join(parts) + "</body></html>"


def _count_text_units(text: str) -> Tuple[int, int]:
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin_words = len(re.findall(r"[A-Za-z0-9']+", text))
    return cjk_chars, latin_words


def _estimate_minutes(
    cjk_chars: int,
    latin_words: int,
    speed: float,
    cjk_rate: float,
    latin_rate: float,
) -> float:
    if speed <= 0:
        return 0.0
    minutes_cjk = cjk_chars / (cjk_rate * speed) if cjk_chars else 0.0
    minutes_lat = latin_words / (latin_rate * speed) if latin_words else 0.0
    return minutes_cjk + minutes_lat


def _parse_positive_float(value: str, fallback: float) -> float:
    try:
        parsed = float(value)
    except ValueError:
        return fallback
    if parsed <= 0:
        return fallback
    return parsed


def _parse_float(value, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _parse_time(value: str) -> Optional[QTime]:
    if not value:
        return None
    parsed = QTime.fromString(value, "HH:mm:ss")
    if parsed.isValid():
        return parsed
    return None


def _format_minutes(minutes: float) -> str:
    total_seconds = max(0, int(minutes * 60))
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _format_seconds(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"














