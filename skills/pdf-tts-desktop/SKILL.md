---
name: pdf-tts-desktop
description: Build a desktop app that imports PDF files, extracts and displays text, and reads it aloud with user-controlled playback speed. Use when implementing PDF text extraction, UI for reading, or TTS playback controls.
---

# PDF TTS Desktop

## Goal
Build a cross-platform desktop app that lets users:
- Select a PDF file
- Extract and display its text
- Play back the text with adjustable speed
- Fit playback speed to finish within a target duration, with customizable 1.0x reading rates
- Auto-pause playback after a user-specified timer (pause, not stop)
- Show remaining time during playback

## Default stack
Prefer Python + PySide6 + PyMuPDF + pyttsx3 unless the user explicitly chooses another stack.
- UI: PySide6 (Qt)
- PDF text: PyMuPDF (fitz)
- TTS: pyttsx3 (offline, uses system voices)

If the user wants web tech, switch to Electron + pdf.js + Web Speech API.

## Workflow
1. Scaffold UI with three panes: file picker, text viewer, playback controls.
2. Implement PDF import and text extraction.
3. Display text with basic pagination or scrolling.
4. Implement TTS playback with play/pause/stop and speed control.
5. Add target-duration input that auto-adjusts speed.
6. Add 1.0x baseline rate inputs (Chinese chars/min + English words/min).
7. Add pause timer that pauses (not stops) playback after the selected time.
8. Show remaining time at the bottom-right.
9. Persist user settings locally.

## UI checklist
- File picker button and file path display
- Text area with selectable text
- Play/Pause/Stop buttons
- Speed slider (0.5x to 3.0x) with numeric label
- Target duration input with a dialog time picker
- Baseline rate inputs for 1.0x (Chinese chars/min, English words/min)
- Pause timer dialog that sets auto-pause (acts like pause)
- Remaining time label (bottom-right)
- Status line showing current page/paragraph and playback state
- Page header labels styled in the viewer (UI-only, excluded from TTS)

## PDF extraction notes
- Extract per page and keep page boundaries.
- Normalize whitespace; preserve paragraph breaks when possible.
- Render page headers in the UI only; build TTS chunks from page text so headers are not spoken.
- Handle image-only PDFs by warning the user (no OCR in v1).

## TTS playback notes
- Split text into chunks (sentences or paragraphs) to avoid long blocking calls.
- Maintain a queue and allow skipping.
- Apply speed to the TTS engine; if not supported, approximate by adding pauses.
- In PySide6, prefer `pyttsx3.startLoop(False)` with `engine.iterate()` driven by `QTimer` to avoid thread/event issues.
- Fit-to-duration: estimate time from text stats (Chinese chars + English words) and set the speed multiplier.
- If required speed exceeds max, clamp and report achievable time.
- Pause timer: use a single-shot timer that calls pause logic (do not reset position).

## Local config notes
- Store lightweight preferences with Qt `QSettings` (Windows registry on Windows, plist on macOS, ini on Linux).
- Persist: speed, voice, target duration, baseline rates, pause timer.

## Testing checklist
- Small text PDF
- Large multi-page PDF
- Mixed language (Chinese + English)
- Corrupted or password-protected PDF
- Target duration fitting for 1, 3, 5, 10 minutes
- Custom baseline rates and verify auto-fit speed
- Pause timer triggers pause (position retained)
- Remaining time updates while reading

## References
- See references/stack-python-pyside6.md for a concrete implementation outline.
- See references/stack-electron.md if switching to Electron.
