# Electron Stack

## Dependencies
- Electron
- pdf.js (renderer)

## Approach
- Renderer loads PDF via pdf.js and extracts text content.
- Use Web Speech API (speechSynthesis) for playback.
- Build UI in HTML/CSS/JS; main process handles file dialogs.

## Notes
- speechSynthesis voices vary by OS and language.
- Handle long text by splitting into sentences.
- Keep a playback queue and highlight current sentence.
