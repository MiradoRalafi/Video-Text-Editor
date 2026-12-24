# Project plan

## Goal

Open any video, see every text in it, click one, type the replacement, export. The user never has to look up a timestamp.

## What the user does

1. **Drop a video** on the window. Scanning starts by itself, showing what it finds. The editable list appears at the end.
2. **Click a text**, in the list or directly on the video. The player jumps to it.
3. **Type the new text.** The preview shows the original erased and the new text in its place, with a similar size and colour.
4. **Export.** The original file is never modified.

```
+--------------------------------------------------------------------+
| Open   Save   Undo  Redo              [+ Add text]      [ EXPORT ] |
+----------------------+---------------------------------------------+
| TEXTS (12)  [search] |                                             |
|                      |                                             |
| 0:03  Welcome        |            video preview                    |
|       > Bienvenue    |     (click a text to select it,             |
| 0:08  Our services   |      drag to move, corners to resize)       |
|       > [type here]  |                                             |
| 0:15  Contact us     +---------------------------------------------+
|       (unchanged)    | Font  Size  Colour  Outline  Background     |
|                      | Erase: Auto | Blur | Coloured box | None    |
+----------------------+---------------------------------------------+
| > 0:08 / 1:32   ----[====text====]------[==text==]---------------- |
+--------------------------------------------------------------------+
```

Rules for the interface:

- A text that was not edited is left exactly as it is in the video.
- Timestamps are shown but only need touching to correct a mistake, by dragging the ends of a bar.
- Style options stay hidden until a text is selected.
- Everything can be undone. Work is auto-saved to a project file.
- Interface in English and French.

**Adding a text:** the button places one at the current moment, in the middle of the picture. Drag it into place, then drag its bar on the timeline.

## How it works

| Step | Method |
|---|---|
| Find texts | OCR on 2 to 3 frames per second, skipping frames that have not changed |
| Group into one entry | Same place and similar wording across frames is one text. The most frequent reading wins, which corrects one-off errors |
| Exact start and end | Search frame by frame around the first and last sighting |
| Moving text | Straight-line movement between sightings. Finer tracking is planned (milestone 4) |
| Match style | Estimate size, text colour and outline from the pixels. The font is chosen by the user: identifying it reliably is not realistic |
| Erase | See below |
| Export | Draw the new text, encode with FFmpeg, copy the audio unchanged |

### Erasing

`Auto` tries these in order, and the user can override it for each text:

1. **Flat or gradient background:** fill from the surrounding colours.
2. **Moving background:** recover the hidden pixels from nearby frames. *Planned (milestone 4).*
3. **Anything else:** OpenCV inpainting.
4. **Manual alternative:** blur or coloured box behind the new text.

## Technology

| Part | Choice |
|---|---|
| Language | Python 3.12 |
| Interface | PySide6 (Qt 6) |
| OCR | RapidOCR with PP-OCRv6 small, on ONNX Runtime, CPU only |
| Image processing | OpenCV, NumPy |
| Video input and output | PyAV (FFmpeg libraries) |
| Packaging | PyInstaller and an installer, built on Windows by GitHub Actions |

**Windows 10 and 11, 64-bit.** Windows 7 is out of scope. Current ONNX Runtime and Qt 6 do not support it, so it would mean freezing on Python 3.8 and Qt 5, which no longer get updates.

## Checked before writing this plan

Tested on Linux, 4 CPU cores, with 1280x720 still images and overlaid text in French, English, German and Spanish:

- **OCR:** 23 of 24 lines read exactly over five photos and one noise image. The one error was a missing accent. No real video has been tested yet.
- **Speed:** 0.4 to 0.7 s per image. Without skipping any frames, a 10-minute video would take roughly 10 to 20 minutes to scan at 2 to 3 frames per second.
- **Inpainting:** 0.13 to 0.15 s per frame. Clean over smooth areas, visible smudges over patterned or detailed ones.

## Known limits

- Text over a detailed background that never moves cannot be erased invisibly without generative AI. Blur or a box is the answer there.
- OCR also reads logos, signs and shirts. These appear in the list and can be ignored.
- Handwriting, very stylised lettering, and text that rotates or passes behind objects will need manual correction.
- Only Latin-alphabet languages were tested. Other scripts, such as Cyrillic, Arabic or Korean, may need an additional model.

## Milestones

Milestones 1 to 3 are built. 4 and 5 are next.

1. **Engine:** scan a video, group texts, find timestamps, erase, redraw, export. Tested on generated videos where the right answer is known.
2. **Interface:** window, list, click to edit, preview, timeline, add text, save, undo.
3. **Windows package:** installer built and started automatically on Windows. *First usable version.*
4. **Moving text and moving backgrounds:** tracking and recovery from nearby frames.
5. **Polish:** fades, spreadsheet export and import of the texts, optional GPU encoding, tuning on real videos.
