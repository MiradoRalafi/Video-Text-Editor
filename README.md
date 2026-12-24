# Video Text Editor

A Windows app that finds the texts in a video, lets you click and rewrite them, and exports a new video. Built mainly for translating on-screen text by hand.

- Texts and their timestamps are detected automatically
- New texts can be added anywhere, at any time
- Runs entirely on your computer: videos are never uploaded
- No generative AI and no LLM. Text detection uses OCR, a small recognition model that reads text and generates nothing

## Install (Windows 10 or 11, 64-bit)

1. Open the [latest successful build](../../actions/workflows/windows.yml) and download **VideoTextEditor-Setup** at the bottom of the page.
2. Unzip it and run `VideoTextEditor-Setup.exe`. No administrator rights are needed.
3. The app is not signed, so Windows may show "Windows protected your PC". Choose **More info**, then **Run anyway**.

## Use

1. Drop a video on the window and let it look for texts.
2. Click a text, in the list or on the picture, and type the new one. **Enter** goes to the next text, **Shift+Enter** starts a new line.
3. Click **Export video**. The original file is never changed.

| To | Do this |
|---|---|
| Move or resize a text | Drag it, or drag one of its corners |
| Remove a text from the video | ✕ in the list, or Delete |
| Change when a text is shown | Drag the ends of its bar on the timeline |
| Add a text | **Add text** |
| Hide smudges left by an erased text | **Behind the text**: Blur or Coloured box |
| Compare with the original | Hold **Show original** |
| Zoom the timeline | Mouse wheel over it |

Work is saved automatically and comes back when the same video is opened again. **Save** creates a project file you can keep or move.

## Limits

- Text on a detailed background leaves visible smudges when erased. Use Blur or a Coloured box.
- The original font is not identified. Size, colour, weight and outline are estimated.
- Text moving in a straight line between readings is followed. Fast, irregular or rotating movement is not yet followed well.
- HDR video is exported in standard 8-bit colour.
- Subtitles stored as a separate track are not copied to the new video.

## Development

```
pip install -r requirements-dev.txt
python -m vte
python -m pytest
```

`python -m vte --selftest some_folder` checks a whole copy of the app from scan to export. See [PLAN.md](PLAN.md) for the design.

The PyAV library bundles FFmpeg with x264, which is under the GPL. This matters if you distribute the app to others.
