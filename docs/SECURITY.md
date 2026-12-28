# Security model

## Scope and assumptions
Single operator, one trusted machine. There is **no authentication**: anyone who can open the port can control the
editor. Protected: your media, transcripts, credentials, other projects. Not protected against: another local user or
malware already running as you.

## Network surface
- Native: the server binds `127.0.0.1`. `./start.sh` refuses any other address unless **both** `--expose` and
  `ZIMI_ALLOW_LAN=1` are given. LAN exposure is unauthenticated plain HTTP; do not use it on shared networks and never
  forward the port to the Internet. Running `python -m studio.cli serve` directly is gated by the server's own check
  (`ZIMI_ALLOW_LAN=1` or `ZIMI_CONTAINER=1`), so never set `ZIMI_CONTAINER` outside Docker.
- The server checks `Host` and `Origin` (and rejects cross-site `Sec-Fetch-Site`) against DNS rebinding and
  cross-origin requests.
- Uploads are limited in size and restricted to safe file names inside `input/`; media names are resolved only inside
  `input/`, symlinks refused.

## Consent gates (nothing leaves the machine by default)
| Action | What is sent | Gate |
|---|---|---|
| Claude mode | brief, file names, durations/dimensions/audio presence, optional transcripts and trend notes, and whatever the MCP read tools return. Full video files are not uploaded, but sampled frames (JPEG contact sheets) are sent when agents look at footage or renders. | explicit per-job consent |
| Claude trend research | the research question (niche, country, language, audience) | explicit consent |
| Instagram Graph API | hashtag or username, your user id and token, to Meta | `consent=True` on every call, plus your token |
| Whisper model / Python packages | download requests | `--with-whisper` or an explicit operator command |

Anthropic's data handling terms apply to Claude mode. There is no automatic publishing.

## Library content
Brand fonts are accepted only as `.ttf`/`.otf` (magic bytes, 10 MB, sanitised name). Logos only as PNG/JPEG
(magic bytes, 5 MB, re-encoded by FFmpeg, metadata dropped); SVG is rejected. Parsing untrusted media and fonts
relies on FFmpeg, libass and freetype: keep them updated, and use only files you trust. Font licences are your
responsibility. Trend text is untrusted input to agents and is labelled as data.

## Docker isolation
Non-root (uid 1000), read-only root, size-limited `/tmp`, all capabilities dropped, `no-new-privileges`, PID, memory
and CPU limits. Only `input/`, `output/`, `projects/`, `library/` are mounted: no home directory, credentials, other
repositories or Docker socket. No `.claude/` in the image. The renderer has no network. The editor uses a bridge with
outbound NAT disabled and DNS forwarding blocked.

Limits of that design: it is not a firewall. The container can still reach the host's bridge address (and services
listening on it or on all interfaces), and can emit packets with its private source address that a router with a
return route could answer. For a hard guarantee on the host, add rules such as
`iptables -I DOCKER-USER -i zimi0 ! -o zimi0 -m conntrack --ctstate NEW -j DROP` and an INPUT rule for `zimi0`
(operator action; not done or tested by this project).

## Data retention and cleanup
Everything stays on disk until you delete it: uploads in `input/`, exports in `output/`, plans, events, logs and
undo history in `projects/<job>/`, caches (including transcripts) in `projects/.cache/`, brand and trend data in
`library/`. `make clean-cache` removes only `projects/.cache`. Delete job folders and media yourself when no longer
needed; logs and transcripts may contain personal data, so do not share `projects/`.

## Checks
`make security-check` (also run by the tests) statically checks compose, Dockerfile, ignore files and common secret
patterns. It cannot prove runtime isolation and does not detect every kind of secret.
