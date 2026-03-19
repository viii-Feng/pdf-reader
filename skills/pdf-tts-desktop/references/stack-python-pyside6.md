# Python + PySide6 Stack

## Dependencies
- PySide6
- PyMuPDF (fitz)
- pyttsx3

## Minimal architecture
- ui/main_window.py: window layout and signals
- services/pdf_reader.py: open PDF, extract per-page text
- services/tts_player.py: queue, play/pause/stop, speed control
- state/app_state.py: current file, pages, speed, playback status

## Extraction outline
- open PDF with fitz.open(path)
- iterate pages, page.get_text("text")
- store list of page strings
- warn if a page is empty

## TTS outline
- init pyttsx3 engine
- set engine.setProperty("rate", rate)
- manage queue of text chunks
- use background thread to avoid UI blocking
- emit signals for progress

## Speed mapping
- slider 0.5x..2.0x -> rate 100..300 (tune)
- show numeric value next to slider

## UI wiring
- file picker -> load PDF -> populate viewer
- play button -> start from current cursor or page
- pause -> engine.pause (if supported) or stop and remember position
- stop -> reset position
