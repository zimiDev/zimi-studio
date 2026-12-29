<p align="right"><a href="README.uz.md">🇺🇿 O'zbekcha</a></p>

<p align="center"><img src="docs/assets/vidrok-logo.png" alt="VIDROK" width="260"></p>

<h1 align="center">VIDROK</h1>

<p align="center"><b>A local video studio for Reels: drop in raw footage or a few lines of text, get a finished MP4.</b></p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue.svg">
  <img alt="Platform: Linux and macOS" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg">
  <img alt="Works with Claude Code" src="https://img.shields.io/badge/works%20with-Claude%20Code-orange.svg">
</p>

<p align="center"><img src="docs/assets/studio-view.png" alt="VIDROK view: media, preview, agents and multi-track timeline after a local edit (synthetic demo footage)" width="100%"></p>

Version 1.0.0 (formerly ZIMI Studio). See the [changelog](CHANGELOG.md). The `./zimi` command, the `zimi` MCP server and `ZIMI_*` settings keep working.

## What it does

- **Reels from raw footage.** Finds good moments, cuts silences, reframes to 9:16, adds titles and captions, then renders.
- **Text-to-motion reels.** Type a few lines and get a poster-style animated video with synthesized sound. No footage needed.
- **Studio view.** A browser editor with a multi-track timeline where you watch agents work live and change anything by hand.
- **15 Claude Code editor agents.** Director, editor, motion, colorist, audio, captions, QA and more, optional.
- **Everything local.** Python and FFmpeg on your computer. Nothing is uploaded or published automatically (see [privacy](#privacy-and-rights) for what Claude mode sends).

<p align="center"><img src="docs/assets/motion-demo.jpg" alt="Five frames of a generated text-to-motion reel in Uzbek" width="100%"></p>

## Quick start in 3 steps

```bash
# 1. Clone
git clone https://github.com/zimiDev/zimi-studio.git
cd zimi-studio

# 2. Start
./start.sh

# 3. Open in your browser
#    http://127.0.0.1:8765
```

Drop your videos (and your own music or images) anywhere on the page, choose **Make my video**, say where you will post it, and download the MP4. More videos can wait in the render queue. Files in the `input/` folder show up too.

For local transcription (captions from speech), start with `./start.sh --with-whisper`. It needs network access once; the model is about 460 MB.

## Use it with Claude Code

```bash
cd zimi-studio
claude
```

Approve the `zimi` MCP server when Claude Code asks (once). The project also ships hooks in `.claude/settings.json` that record agent activity to local files for the Studio view. Keep `./start.sh` running in another terminal if you want to watch in the browser.

Then just ask, in your own language:

| English | O'zbekcha |
|---|---|
| "Start. What can you do?" | "Boshla. Nima qila olasan?" |
| "Make a 30 second Reel from the videos in input/." | "input/ papkasidagi videolardan 30 soniyalik Reels montaj qil." |
| "Make a text video: 'New year, new plans', 'Are you ready?'" | "Matnli video yasa: 'Yangi yil, yangi rejalar', 'Tayyormisiz?'" |
| "Open the studio so I can watch the agents." | "Studiyani och, agentlar ishini ko'ray." |

## Command line

No Claude needed. Results go to `output/`.

```bash
# Text-to-motion reel (repeat --line, one per scene)
./vidrok motion --line "2026 is over." --line "Ready for 2027?" --cta "Follow for more" --language en

# Assemble one video from files in input/
./vidrok assemble my-clip.mp4 --duration 30

# Status and QA of a project (job ids are listed by: ./vidrok projects)
./vidrok status <job-id>
```

Renders are preview quality by default; add `--quality full` for full resolution. All options: `./vidrok --help` and `./vidrok <command> --help`.

## Requirements

- Linux or macOS
- Python 3.10 or newer
- FFmpeg with `libx264` and the `ass`, `xfade`, `drawtext` and `loudnorm` filters (`./start.sh` checks this)
- Optional: [Claude Code](https://claude.com/claude-code) for the agents, `faster-whisper` for transcription, Google Chrome for browser tests

No other Python packages are needed.

## Docker

`make docker-up` runs the offline editor (no Claude inside the container). CI builds the image, renders a video inside it and checks that it is non-root, read-only and has no way out to the Internet. The container runs as user 1000, which must be able to write to `input/`, `output/`, `projects/` and `library/`. See [docs/DEPLOY.md](docs/DEPLOY.md).

## How the agents work

```
your request
     |
 director  (plans, delegates, decides)
     |
     +-- look:    research, trend, audio
     +-- plan:    scriptwriter, storyboard
     +-- cut:     editor
     +-- polish:  visual, colorist, brand, motion, captions, copywriter
     +-- check:   qa  <-->  fixes (max 2 loops)
     +-- output:  renderer
     |
 zimi MCP server  -->  timeline.json  -->  FFmpeg  -->  output/*.mp4
```

Agents change the project only through the local `zimi` MCP server. Every edit is validated, versioned, undoable and labelled with who made it. The deterministic local pipeline is shown as **STAGE**, never as an AI agent. Full roster and tools: [docs/AGENTS.md](docs/AGENTS.md).

### A real session, not a mock-up

These captures come from one real, unedited Claude Code run (`claude --agent director`, 47 turns, about $1.44 of usage) that turned a 10-minute film into a 30-second Reel. Every **CLAUDE** badge, cursor and console line is a recorded event from that run; nothing was staged or drawn in.

<p align="center"><img src="docs/assets/agents-session.gif" alt="Studio view during a real Claude agent session: events stream into the console while clips appear on the timeline" width="100%"></p>

| The editor agent reframing clips | Agents and the local pipeline working together | The director reviewing its own render |
|---|---|---|
| <img src="docs/assets/agents-editing.jpg" alt="Director and Editor agents working, with the editor's cursor on the timeline"> | <img src="docs/assets/agents-live.jpg" alt="Claude agents (director, audio, visual) next to STAGE render steps, with coloured agent cursors on the timeline"> | <img src="docs/assets/agents-review.jpg" alt="The director calls get_render_frames to inspect the finished render before reporting"> |

<sub>Footage: Big Buck Bunny © Blender Foundation, CC BY 3.0 (peach.blender.org). Captures from a preview render.</sub>

## Privacy and rights

- **No auto-publishing.** You review and upload the video yourself.
- **No music is fetched.** Use your own or licensed audio. Sound effects in motion and story modes are synthesized locally with FFmpeg.
- **Claude is optional.** Without it, your media is processed on your computer only.
- **With Claude, data is sent to Anthropic.** This includes your requests, project metadata, and sampled video frames when agents look at footage. Transcript text is sent only with your explicit consent. The web UI's Claude mode asks for consent per job.
- **Use your own or licensed footage.** You are responsible for rights, consent of people shown and font licences.
- The server listens on `127.0.0.1` only and has **no password**. Do not expose it to a network you do not trust. See [docs/SECURITY.md](docs/SECURITY.md).

## Honest status

**Verified** (Linux):
- the automated unit, integration and rendering tests, including the MCP server over stdio and the command line;
- browser tests in Chrome at desktop, tablet and mobile sizes, with drag and drop and the render queue;
- the Docker build, a render inside it and its isolation;
- a [real-footage test](scripts/real_footage_test.py) in CI: 174 s of public-domain NASA footage becomes a 29 s 1080×1920 video, and a new transcription of the finished file matches its captions by 98.8% (English). See the [test report](TEST_REPORT.md);
- in the [v0.3 report](TEST_REPORT.md): a live multi-agent Claude session on synthetic footage.

**Not verified or limited:**
- macOS has not been tested;
- GPU encoders (NVENC, VAAPI, QSV) are unverified; rendering uses the CPU;
- the Claude agents were **not** re-run for 1.0: their last recorded live runs are from 0.3 and 0.4;
- Windows is not supported;
- auto-edit quality is heuristic: moment selection, cropping and captions can be wrong, so review every video;
- the agents' render review loop works only in interactive `claude` sessions, not in the web UI's Claude mode;
- Uzbek and Russian transcription accuracy has not been measured;
- the Instagram Graph API trend provider was tested against a mock only.

## Contributing

Bug reports and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md).

More docs: [architecture](docs/ARCHITECTURE.md), [HTTP API](docs/API.md), [workflow](docs/WORKFLOW.md), [agent telemetry](docs/AGENT_TELEMETRY.md), [trends](docs/TRENDS.md).

## License

[MIT](LICENSE). VIDROK is an independent project; it is not affiliated with or endorsed by Anthropic or Instagram. You need your own Claude Code access to use the agents.
