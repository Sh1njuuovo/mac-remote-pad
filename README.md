<div align="center">

# Mac Remote Pad

**A lightweight, zero-dependency mobile web remote pad for macOS over Tailscale — designed for controlling desktop AI apps (Antigravity, Codex / ChatGPT, Chrome) comfortably from an iPhone.**

[![Platform](https://img.shields.io/badge/macOS-Apple_Silicon_%7C_Intel-111111?logo=apple&logoColor=white)](#prerequisites)
[![Python](https://img.shields.io/badge/Python-3.11%2B_Stdlib_Only-3776AB?logo=python&logoColor=white)](#quick-start)
[![Dependencies](https://img.shields.io/badge/Dependencies-Zero-10A37F)](#architecture)
[![Network](https://img.shields.io/badge/Tailscale-Private_Only-4A90E2)](#security-model)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

**English** | [简体中文](./README.zh-CN.md)

<br/>

<table>
  <tr>
    <td align="center" width="33%">
      <img src="./docs/images/chat-mode.png" alt="Native Markdown Chat Reader Mode" width="240" /><br/>
      <sub><b>Chat Mode</b> — Real-time SSE Markdown stream, live tool status &amp; one-tap code copy</sub>
    </td>
    <td align="center" width="33%">
      <img src="./docs/images/screen-mode.png" alt="Low-Bandwidth Screen Mode" width="240" /><br/>
      <sub><b>Screen Mode</b> — Fast/Clear quality toggle, frosted toolbar, pinch-zoom &amp; tap-to-click</sub>
    </td>
    <td align="center" width="33%">
      <img src="./docs/images/conversation-drawer.png" alt="Conversation & Project Switcher" width="240" /><br/>
      <sub><b>Project &amp; Chat Switcher</b> — Switch threads or start a new chat per project</sub>
    </td>
  </tr>
</table>

</div>

---

## Why Mac Remote Pad?

When you supervise long-running AI agent tasks on a Mac from an iPhone over Tailscale, existing remote tools leave an awkward gap:

| Tool Category | Great At | Pain Points on a 6.1" Phone |
| :--- | :--- | :--- |
| **Remote Desktop** (RustDesk, VNC, Moonlight) | Full desktop streaming, unlocking the macOS lock screen, dragging windows. | Shrinking a Mac display into a phone screen makes buttons tiny; iOS soft keyboards cover the bottom chat box; Chinese/Japanese IME and voice dictation often drop or scramble characters. |
| **SSH / Terminal Apps** (Termius, Blink + tmux) | Crisp native mobile typing for CLI workflows. | Cannot interact with GUI desktop apps like **Antigravity**, **Codex (ChatGPT desktop)**, or **Chrome**. |
| **Mac Remote Pad** | **Daily GUI AI chat from your phone** — native iOS keyboard/dictation, one-tap app & conversation switching, auto-focus chat input, and low-bandwidth screen snapshots. | Intentionally scoped: keep **RustDesk** (or macOS Screen Sharing) as your companion for unlocking the lock screen and heavy desktop dragging. |

**Mac Remote Pad** is a single-screen, portrait-first dark PWA served directly from your Mac using only the **Python standard library** and native macOS frameworks (`CoreGraphics`, `ApplicationServices` Accessibility, `screencapture`, `pbcopy`, `osascript`).

---

## Key Features

- **One-Tap App Switcher**: Pinned top bar for **Antigravity**, **ChatGPT (Codex)**, and **Google Chrome** (highlights the active frontmost app), plus a `…` menu listing all other running GUI apps.
- **Native Conversation Switcher & New Chat per Project** *(Antigravity & Codex/ChatGPT)*:
  - Reads your live sidebar via macOS Accessibility — including conversations scrolled off-screen.
  - Switch any conversation or open a **New Conversation inside a specific Project** with one tap (`AXPress`) — zero screen zooming or poking tiny sidebar rows.
- **Hands-Free Chat Input Auto-Focus**:
  - When **Antigravity** or **Codex (ChatGPT)** is frontmost, tapping **Send** or **Paste** automatically locates and focuses the chat input box before pasting — even right after switching apps or conversations.
  - Preserves your last tapped scroll target so scrolling chat history never gets hijacked by the input box.
- **Native iOS Typing & Voice Dictation**:
  - Fixed bottom multi-line composer (`100dvh` + `visualViewport` keyboard-aware compact layout) works seamlessly with iOS Chinese/English IME, multi-line newlines, and voice dictation.
  - **Send** (`pbcopy` → `Cmd+V` via physical keycode `9` → `Enter`), **Paste Only**, **Enter**, and **Esc** buttons.
- **Native Markdown Chat Reader (`Screen | Chat` Toggle)** *(Antigravity & Codex/ChatGPT)*:
  - Switch to **Chat** mode to read the active conversation as a clean, scrollable native mobile chat stream (Markdown headings, bold, lists, blockquotes, horizontal rules, inline code, horizontally scrollable code blocks with **one-tap Copy** including iOS HTTP fallback) directly from Antigravity's local transcript or Codex's `state_5.sqlite` + rollout logs — zero zooming or panning.
  - Uses **Server-Sent Events (`/api/transcript/stream`)** backed by incremental byte-offset log parsing and short-TTL window caching for instant sub-second updates (with a live breathing sync indicator, automatic polling fallback, and zero background drain when hidden), displays live tool-execution status (e.g. reading files, editing code, running commands), floats the frosted refresh button unobtrusively at the bottom-right for maximum reading height, and surfaces a **Jump to Bottom** button when scrolled up.
- **Fast Low-Bandwidth Screen Viewer**:
  - Automatically downscales & compresses Retina screenshots with macOS native `sips` and offers a one-tap **Clear / Fast** quality toggle in the frosted toolbar (`1440px` / quality `60` vs. `960px` / quality `45`, down to about `60 KB` per frame), served over **HTTP/1.1 Keep-Alive** with **Gzip** compression and **`ETag` / `304 Not Modified`** frame skipping.
  - Supports pinch-to-zoom, pan, compact `1x / 2x` toggle, **View-Only** anti-accidental-tap switch, tap-to-click with ripple feedback, adaptive auto-refresh (`1s` while changing, backing off to `2.5s` when idle), and directional `↑ / ↓` scrolling targeting your last tap location.
- **Native-Grade iOS PWA Experience**:
  - Includes a bespoke dark-obsidian + mint **Home Screen icon** (`icon.svg` + `180×180` `icon.png`) and `manifest.json`, so **Safari → Add to Home Screen** looks and launches like a native dark utility app.
- **Private & Zero-Dependency**:
  - Zero `pip install`, zero Node/npm build steps, zero external CDNs.
  - Strictly allows only loopback (`127.0.0.0/8`, `::1`) and Tailscale (`100.64.0.0/10`, `fd7a:115c:a1e0::/48`) client IPs; protected by a persistent 6-digit `.pin` and `HttpOnly; SameSite=Strict` session cookie.

---

## Mobile Layout

```text
┌────────────────────────────────────┐
│ [Antigravity] [ChatGPT] [Chrome] … │  One-tap GUI app switching
├────────────────────────────────────┤
│ [💬 Current Chat ▾]  [ViewOnly][1x]│  Tap to switch chat / + New in Project
│                                    │
│       Mac Screen Snapshot          │  Pinch-to-zoom, pan, or tap-to-click
│     (cursor & tap ripple shown)    │  (auto-refreshes after every action)
│                                    │
│       [↻] [Auto] [Clear] [↑] [↓]   │  Scroll follows your last tap position
├────────────────────────────────────┤
│ [ Native iOS Input / Dictation   ] │  Auto-lifts cleanly above iOS keyboard
│ [Paste] [Enter] [Esc]     [Send ↑] │  Auto-focuses AGY & Codex input box
└────────────────────────────────────┘
```

---

## Prerequisites

- **macOS** with Python 3.11+ (tested on macOS Apple Silicon + Python 3.13)
- **Tailscale** installed and connected on both your Mac and iPhone (or use over localhost for local testing)
- *(Recommended companion)* **RustDesk** or macOS Screen Sharing for unlocking the Mac if the lock screen engages while you are away

---

## Quick Start

### 1. Clone and Launch on Mac

```bash
git clone https://github.com/Sh1njuuovo/mac-remote-pad.git
cd mac-remote-pad
./start.sh
```

On first run, `start.sh` generates a 6-digit PIN saved to `.pin` (`chmod 600`) and prints your URLs:

```text
本机       http://127.0.0.1:8799
Tailscale  http://100.x.y.z:8799
PIN        123456
```

### 2. Grant macOS Permissions (One-Time)

In **System Settings → Privacy & Security**, enable permissions for the terminal app running `start.sh` (e.g., **iTerm** or **Terminal**):

1. **Screen & System Audio Recording** *(required for screen snapshots)* — after enabling, fully quit (`Cmd + Q`) and reopen your terminal app so macOS applies the grant.
2. **Accessibility** *(required for tap-to-click, scroll, auto-focus, and conversation switching)*.
3. **Automation → System Events** *(approve the one-time system dialog on your first Send / Paste)*.

### 3. Open on iPhone

1. Turn on **Tailscale** on your iPhone.
2. Open `http://<your-mac-tailscale-ip>:8799` in **Safari** and sign in with the 6-digit PIN (persists for 30 days even across server restarts).
3. Tap **Share → Add to Home Screen** in Safari for a full-screen, native-app-like experience.

---

## Configuration

All settings are optional environment variables:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `REMOTE_PAD_HOST` | `0.0.0.0` | Bind address (access is still restricted by the IP allowlist below). |
| `REMOTE_PAD_PORT` | `8799` | HTTP listening port. |
| `REMOTE_PAD_PIN` | *(auto-generated `.pin`)* | Custom login PIN overriding the local `.pin` file. |
| `REMOTE_PAD_MAX_PX` | `1440` | Maximum image edge in pixels for `sips` screenshot downscaling. |
| `REMOTE_PAD_JPEG_QUALITY` | `60` | JPEG quality (`0–100`) passed to `sips` for screenshot compression. |

---

## Security Model

- **Network Allowlist**: Every incoming request is checked against `127.0.0.0/8`, `::1/128`, `100.64.0.0/10` (Tailscale IPv4 CGNAT), and `fd7a:115c:a1e0::/48` (Tailscale IPv6), including IPv4-mapped IPv6 addresses. All other source IPs receive `HTTP 403`.
- **PIN & Cookie Session**: A random 6-digit PIN is written to `.pin` (`0600`, gitignored). `POST /api/login` verifies the PIN with constant-time comparison and sets an `HttpOnly; SameSite=Strict` cookie valid for 30 days.
- **macOS Lock Screen Respect**: When macOS is locked, `CGSessionCopyCurrentDictionary` detects the locked state and cleanly refuses screen capture / input with an explicit reminder to unlock first (e.g. via RustDesk).

---

## Architecture

```text
mac-remote-pad/
├── server.py            # Python stdlib HTTP/1.1 server + CoreGraphics / AXUIElement / SSE / screencapture
├── start.sh             # Simple launcher printing loopback/Tailscale URLs and PIN
├── static/
│   ├── index.html       # Portrait-first PWA markup + conversation switcher dialog
│   ├── styles.css       # Obsidian & mint minimal dark UI + frosted floating toolbar + compact keyboard mode
│   ├── app.js           # Pinch/pan/tap math, SSE live reader, Markdown + code copy, conversation drawer
│   ├── icon.svg         # Minimal obsidian & mint vector favicon
│   ├── icon.png         # 180×180 Apple Touch Icon for iOS Home Screen
│   └── manifest.json    # Standalone PWA Web App Manifest
├── docs/images/         # Sanitized high-DPI mobile screenshots
└── tests/
    └── test_server.py   # 35 stdlib unittest cases covering HTTP/1.1, Gzip, ETag/304, SSE streams, PWA assets, AX focus & switchers
```

---

## Tips for Daily Use

- **Display Sleep vs. Lock Screen**: Keep your Mac plugged in (`sleep = 0` on AC power) with the lid open and your terminal running `start.sh`. Your Mac display can safely turn off; if macOS later engages the lock screen, unlock once with RustDesk and switch straight back to Mac Remote Pad.
- **Data & Battery**: Leave **Auto** refresh off for everyday use — every tap, scroll, app switch, or message send automatically triggers a fresh snapshot (~1 MB per typical check-in). Turn off Tailscale on your iPhone when you're done to save phone battery.

---

## Running Tests

```bash
python3 -m py_compile server.py
python3 -m unittest discover -s tests -v
```

---

## License

[MIT](./LICENSE)
