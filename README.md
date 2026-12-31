<p align="center"><img src="app/logo.png" width="120" alt="octopus.ia"></p>

# octopus.ia

**A local YouTube video studio driven by Claude Code.** You paste a script and drop in the narration. Octopus then edits the whole long-form video by itself: stock footage, motion graphics, word-by-word captions, music and sound effects. It renders a 60 fps MP4 and then writes the description and thumbnails. Each channel gets its own editing style.

> Português: um estúdio de vídeos para YouTube que roda no seu PC e usa o Claude Code como editor. Você cola o roteiro, solta a narração, e ele monta o vídeo inteiro sozinho.

## What it does

| Step | What happens |
|---|---|
| Script | You paste your own script (human-written, on purpose) |
| Audio | Drop the narration MP3; word timings come from WhisperX on the GPU |
| Music | A music prompt is written from the script; you generate and drop the track |
| Edit | Claude Code plans scenes, finds clips (Envato, Storyblocks, open archives), cuts each clip to the right moment, adds motion graphics in [HyperFrames](https://github.com/heygen-com/hyperframes) and renders on the GPU (NVENC) |
| Final | Watch it in the app, then open the folder to publish |
| Description & thumbs | Chapters from the narration timing, plus 3 thumbnails |

- **Multi-channel:** each channel plugs in its own Claude Code skill (its rules, kit and approved styles). Channel skills are private and not included here.
- **Never repeats footage:** every clip, photo and AI shot is used once per video.
- **Live progress:** a phase bar with elapsed and remaining time and an ETA.
- **Usage panel:** shows Claude and ChatGPT usage (5-hour and weekly windows) and vidIQ credits.

## How it is built

- `app/servidor.py`: a small Python HTTP server (no framework) that runs `claude -p --output-format stream-json` and Codex for each step and streams progress to the page.
- `app/index_v2.html`: the whole UI in one file.
- Channel skills (rules plus a `kit/` of scripts for planning, cutting, captions, mixing and rendering) live in your own `~/.claude/skills` and are not part of this repository.
- `pontes/`: local MCP bridges (Flow image generation, open-licensed image search, thumbnails).
- `extensoes/Flow-Imagens`: a Chrome extension that batches image prompts into Google Flow.

## Requirements

Windows, Python 3.12, Node 20+, FFmpeg 9+, an NVIDIA GPU (recommended), [Claude Code](https://claude.com/claude-code), and optionally the Codex CLI. You also need your own accounts for the stock sites you connect.

```
python app/servidor.py
```

Then open http://127.0.0.1:7777.

## Not included

Downloaded stock media, fonts, sound packs, generated videos and any personal settings. Stock licenses do not allow redistribution, so bring your own.

## License

MIT
