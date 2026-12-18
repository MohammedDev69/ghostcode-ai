# GhostCode AI

A lightweight, privacy-conscious **AI coding agent that lives in the Windows system tray**. Activate a capture session, type or copy a request, press the hotkey again, and get **code only** copied to your clipboard — ready to paste into any editor.

GhostCode AI is a code generator and clipboard utility. It never executes generated code, never installs a service, and **never requests administrator privileges** (manifest `asInvoker`, data under `%LOCALAPPDATA%`).

---

## Highlights

- **Tray-first** — runs silently with no main window. Settings are optional.
- **Session result history** — the tray keeps the last 10 generated results in memory so you can re-copy an earlier one.
- **Clipboard preview** — optional confirmation before clipboard/selected text is sent.
- **Model health check** — verify the configured model is listed by the provider without spending a chat request.
- **Notification controls** — duration, optional sound, and built-in test.
- **Code-only prompting** — a configurable system prompt plus safe Markdown-fence extraction.
- **Token Harbor free model by default** — preconfigured for `https://tokenharbor.ai/v1` and `deepseek-v4.1-flash:free`, with no paid fallback.
- **Provider-agnostic under the hood** — other OpenAI-compatible endpoints remain available for custom configurations.
- **API key kept out of the repo** — Token Harbor keys come from `TOKEN_HARBOR_API_KEY` or a local, git-ignored `tokenharbor.key`; custom-provider keys are protected with Windows DPAPI.
- **Retries, backoff, quota handling, cancellation**, and clear errors.
- **Reliable desktop notifications** — GhostCode draws its own cards above the taskbar, so they work even when Windows toasts are suppressed or Focus Assist is on. Native system notifications remain optional.
- **Multiple input modes** — keyboard capture, clipboard, or auto-copied selection.
- **Password-field awareness** through Windows UI Automation, plus a clipboard-only fallback.
- **No telemetry**, no analytics, no third-party calls except your configured provider.
- **Verified** with 230+ automated tests, including real Windows hotkey/clipboard/DPAPI tests, a live Token Harbor check, and an opt-in desktop end-to-end test.

---

## Requirements

| | |
|---|---|
| OS | Windows 10 (tested 22H2 19045) or Windows 11, 64-bit |
| Runtime (user) | None — the release is a self-contained executable |
| Development | Python **3.12+** (3.13 recommended), PySide6, httpx, Pydantic |
| Privileges | Standard user. No UAC elevation at install, launch, hotkey, capture, clipboard, startup, or update |

No Docker, database, Electron, Node.js, or Windows service is used.

---

## Quick start (release)

1. Download `GhostCodeAI.exe` from [Releases](https://github.com/MohammedDev69/ghostcode-ai/releases/latest)
   and put it in a folder you control, for example:
   `%LOCALAPPDATA%\Programs\GhostCodeAI\GhostCodeAI.exe`
2. Provide your Token Harbor key **without putting it in the repo**:
   - set `TOKEN_HARBOR_API_KEY`, **or**
   - create `%LOCALAPPDATA%\GhostCodeAI\tokenharbor.key` containing only the key.
3. Double-click the EXE. A ghost icon appears in the notification area (green = idle).
4. Right-click the tray icon → **Open Settings → AI Provider**. The base URL and free model are already set; click **Check models**, then **Test API connection**.
5. Save. Press **CTRL + SHIFT + G**, type a request in any application, press **CTRL + SHIFT + G** again.
6. When the tray turns green again, paste with **CTRL + V**.

Optional: **General → Start GhostCode AI when I sign in** writes a single HKCU `Run` entry. No elevation and no HKLM.

---

## Development setup

```powershell
git clone <repository> ghostcode-ai
cd ghostcode-ai

# Python 3.12+; the project pins 3.13 in the included build workflow
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt

.\.venv\Scripts\python.exe main.py
```

Dependencies:

- `PySide6` — tray, optional windows, notifications
- `httpx` — asynchronous HTTP
- `pydantic` — validated configuration
- `pytest` — tests
- `pyinstaller` — executable (dev only)

---

## Using the hotkeys

| Default | Action |
|---|---|
| `CTRL + SHIFT + G` | Start listening / finish listening and process |
| `CTRL + SHIFT + X` | Cancel the current session immediately |

Both are configurable in **Settings → Keyboard**. Hotkeys are registered with Win32 `RegisterHotKey` (no admin). If another application already owns a combination, saving fails with a clear message and the previous hotkey stays active.

The activation hotkey itself is never captured as text. Ctrl/Alt shortcuts, Windows-key combinations, Tab, arrows, and navigation keys are ignored by the capture buffer. Enter inserts a newline, Backspace deletes the last visible character, Shift and international layouts are translated through `ToUnicodeEx`.

### Tray states

| Colour | State | Meaning |
|---|---|---|
| Green ghost | Idle / Completed | No capture, no request. Completed means ready to paste. |
| Yellow ghost | Listening | Capture is active **now**. The hook is installed. |
| Blue ghost | Processing | Request in flight. Capture is off. |
| Red ghost | Error | Something failed; retry from tray or Settings. |

The menu adapts to the state: Current Status, Start Listening, Process Input, Cancel Current Session, Retry Last Request, Copy Last Result, Open Settings, Test API Connection, About, Exit.

---

## Input modes

Configure in **Settings → Keyboard**.

### Keyboard capture (default)
- The global hook is installed only when a session starts.
- Keys always reach the foreground app (`CallNextHookEx`); nothing is suppressed.
- Captured text lives in an in-memory buffer with a configurable size limit. It is never logged or persisted.
- The hook is removed before processing starts.
- Password fields are checked through UI Automation after capture starts; if one is identified, the session aborts and the buffer is cleared.

### Clipboard input
- Pressing the hotkey reads the current clipboard text and sends it immediately.
- Best for password managers, elevated applications, IME-heavy languages, and any situation where global capture is undesirable.
- **Privacy → Disable keyboard capture** forces this mode.

### Selected text
- Select text in another application and press the hotkey.
- GhostCode sends `Ctrl+C` to copy the selection, waits briefly, reads the clipboard, and processes it.
- If the clipboard does not change, it reports “No selected text” instead of sending stale content.

---

## Clipboard preview, history and model check

- **Clipboard/Selected Text preview** (Settings → General): before sending clipboard
  text, GhostCode shows the exact text and character count. Nothing is sent until
  you press **Send**. Disable the checkbox if you prefer the old immediate flow.
- **Recent Results** (tray menu): the last 10 generated results are kept in memory
  for the current run. Copy any earlier result; the history is cleared on exit or
  from Settings → Privacy → **Clear result history**. It is never written to disk.
- **Check models** (Settings → AI Provider): calls `GET /models` without a chat
  request and confirms the configured model is available. For Token Harbor it
  specifically checks `deepseek-v4.1-flash:free`.
- **Notification duration/sound** (Settings → General): choose 2–20 seconds and an
  optional beep for the built-in cards; **Show test notification** verifies.

## AI provider configuration

### Token Harbor (default, free model only)

GhostCode AI ships configured for Token Harbor:

| Setting | Value |
|---|---|
| Base URL | `https://tokenharbor.ai/v1` |
| Chat endpoint | `POST https://tokenharbor.ai/v1/chat/completions` |
| Models endpoint | `GET https://tokenharbor.ai/v1/models` |
| Model | `deepseek-v4.1-flash:free` |
| Auth | `Authorization: Bearer <TOKEN_HARBOR_API_KEY>` |
| Default tokens / temperature | 1024 / 0.7, non-streaming |

**Key resolution order** (the key is never echoed to the UI or logs):

1. `TOKEN_HARBOR_API_KEY`
2. a file named by `TOKEN_HARBOR_API_KEY_FILE`
3. `%LOCALAPPDATA%\GhostCodeAI\tokenharbor.key`
4. `<repo>\.secrets\tokenharbor.key` (git-ignored)

The API key field in Settings is disabled for Token Harbor and the key is **never written to `config.json`**. A locked integration policy rejects any Token Harbor model other than `deepseek-v4.1-flash:free`; there is **no paid fallback**. If the free model fails, the original error is shown and no other model is requested.

Error handling:

| Status | Behaviour |
|---|---|
| 401/403 | Clear invalid/revoked/missing key message; no retry |
| 402 | Free quota exhausted; clear message; **no loop retry** |
| 429 | Rate limit / free quota; clear message; **no loop retry** |
| 5xx | Bounded exponential-backoff retry (configured retry count) |

`usage.total_tokens` is read from the response when present and shown after a successful generation (notification, status window, and settings).

### Custom OpenAI-compatible provider

Custom configurations still use the same generic request shape:

```http
POST {base_url}/chat/completions
Authorization: Bearer {api_key}
Content-Type: application/json

{
  "model": "...",
  "messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
  "temperature": 0.7,
  "max_tokens": 1024,
  "stream": false
}
```

Examples (model names are supplied by you):

| Provider | Base URL |
|---|---|
| OpenAI | `https://api.openai.com/v1` |
| OpenRouter | `https://openrouter.ai/api/v1` (optionally `HTTP-Referer: https://your.site`) |
| Groq | `https://api.groq.com/openai/v1` |
| DeepSeek | `https://api.deepseek.com/v1` |
| LM Studio / Ollama | `http://127.0.0.1:1234/v1` / `http://127.0.0.1:11434/v1` |
| Custom gateway | Any URL implementing the same contract |

Notes:
- For custom providers, the optional key is encrypted with DPAPI and used only for that endpoint.
- Custom headers are entered one per line (`Name: value`). `Authorization` is always generated from the key.
- A Token Harbor base URL is hard-restricted to HTTPS, the `/v1` endpoint, and the free model.
- The optional **Test API connection** sends one small request and does not save or alter the running agent state.
- `GET /models` is implemented in the client and used by the live Token Harbor verification.

---

## Code-only output

The default system prompt (editable) asks the model to return raw code and, for multiple files, one fenced block per file with the path as the fence tag.

Extraction strategies (**Settings → Generation**):

| Strategy | Behaviour |
|---|---|
| Auto (default) | One fenced block → its exact contents. Several named blocks → kept with `=== path ===` markers. Several unnamed blocks → concatenated. No fences → the response itself. |
| Largest block | Best guess at the main artifact. |
| All blocks | Every block, labelled. |
| Raw | The full response with only surrounding blank lines removed. |

Indentation, tabs, and blank lines inside code are preserved. Common fence indentation is removed. Markdown/prose outside a single fence is discarded only when a fence was actually used. Empty or malformed responses become an error, never an empty clipboard.

---

## Privacy and security

- **Capture indicator**: the tray is yellow and remains yellow for the entire capture. No keystroke is captured when idle, processing, completed, or in error.
- **No persistence of input**: the keyboard buffer is memory-only, cleared after use/cancel, and never written to logs.
- **No secure desktop**: Windows does not deliver secure-desktop (UAC/login) input to this hook.
- **Password fields**: Windows UI Automation `IsPassword` is checked on a background thread while listening; on detection the hook is removed and the buffer discarded. This is best-effort — custom controls may not expose the property. Use clipboard mode for password fields.
- **API key at rest**: Token Harbor keys stay in the environment or a local secret file and are never written to `config.json`; custom-provider keys use DPAPI for the current Windows user. Keys never appear in logs or error messages.
- **Token Harbor scope**: the dedicated provider refuses any host other than `tokenharbor.ai`, any base URL other than `/v1`, and any model other than the free one. No paid fallback exists.
- **No telemetry**: the only network request is to the base URL you configure.
- **No execution**: generated code is copied to the clipboard and never run, imported, compiled, or written to disk by GhostCode AI.
- **Logs**: redacted for key-shaped strings; user input is never logged. Logs rotate at 1 MB × 3.
- **Notifications**: by default GhostCode draws its own non-activating cards, so they are visible even when Windows notification settings or Focus Assist suppress system toasts. Optional system notifications are affected by Windows per-app settings.
- **Privileges**: `asInvoker` manifest; HKCU startup only; no services, drivers, kernel hooks, HKLM writes, protected directories, or scheduled-task elevation. The self-test reports whether the current shell is elevated but never requests it.

---

## Data locations

| Item | Path |
|---|---|
| Configuration | `%LOCALAPPDATA%\GhostCodeAI\config.json` |
| Token Harbor key (optional) | `%LOCALAPPDATA%\GhostCodeAI\tokenharbor.key` (never committed) |
| Logs | `%LOCALAPPDATA%\GhostCodeAI\logs\ghostcode.log` |
| Self-test report | `%LOCALAPPDATA%\GhostCodeAI\selftest.json` |
| Startup entry | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\GhostCodeAI` |

Set `GHOSTCODE_HOME` to isolate a development or portable profile. The folder inherits the current user's profile ACLs; no privileged directories are touched.

---

## Building the executable

```powershell
# Full pipeline: icons → tests → one-folder → one-file → manifest verification → release/
.\build\build.ps1

# Faster packaging loop
.\build\build.ps1 -SkipTests -OneFolderOnly -Clean
```

Outputs:

- `dist\GhostCodeAI\GhostCodeAI.exe` — one-folder bundle (fast start)
- `dist\GhostCodeAI.exe` — one-file, self-contained, windowed
- `release\` — deliverable folder with the EXE, docs, and SHA-256
- `build\manifest-onefile.json` / `manifest-onedir.json` — verification evidence

The build embeds `build\app.manifest` (`asInvoker`, per-monitor DPI, Windows 10/11 support), `assets\app.ico`, and version resources. It uses no console subsystem, no installer, and no admin step.

Manual build command equivalent:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --onefile `
  --name GhostCodeAI --icon assets\app.ico --manifest build\app.manifest `
  --version-file build\version_info.txt main.py
```

---

## Testing

```powershell
# Unit/integration tests: 230+ tests, no desktop interaction
.\.venv\Scripts\python.exe -m pytest -q

# Real Windows hotkey/capture/clipboard flow against a local mock API
$env:GHOSTCODE_RUN_INTEGRATION = "1"
.\.venv\Scripts\python.exe -m pytest tests\integration\test_live_flow.py -q -s

# Live Token Harbor: /models, free-model chat, usage, and the full tray flow
$env:GHOSTCODE_RUN_TOKENHARBOR_LIVE = "1"
.\.venv\Scripts\python.exe -m pytest tests\integration\test_tokenharbor_live.py -q -s

# Verify a built EXE's PE architecture, GUI subsystem, manifest, icon, version
.\.venv\Scripts\python.exe build\verify_exe.py dist\GhostCodeAI.exe

# Headless runtime diagnostics (written to JSON even in windowed builds)
dist\GhostCodeAI.exe --selftest --selftest-output build\selftest.json
```

What the automated suite covers: state transitions; hotkey parsing/collision/real registration; hook lifecycle; Unicode/Backspace/multiline buffers; clipboard round-trips and lock failures; code extraction (fenced/plain/multi-file/indentation/CRLF); API success/auth/429/timeout/retry/redaction; config validation and DPAPI; single-instance IPC; tray/menu states; settings forms and save/rollback; logging redaction; and a static privilege/telemetry audit.

The live integration test launches the app (or a frozen EXE via `GHOSTCODE_APP_EXE`), focuses its own window, sends the real global hotkey and keystrokes, receives a response from a localhost mock provider, and verifies the clipboard. It refuses to type if its window is not foreground.

The opt-in Token Harbor live test additionally calls `GET /v1/models` (confirming `deepseek-v4.1-flash:free` is listed), sends a real non-streaming chat request with usage, and runs the full tray hotkey flow against the real free model. The key is never printed.

---

## Known limitations (honest list)

1. **Free model only**: the Token Harbor integration refuses paid models and performs no fallback. If `deepseek-v4.1-flash:free` is unavailable or the quota is exhausted, the request fails with the provider's message.
2. **IME composition** (Chinese/Japanese/Korean and some Indic input) is not reconstructed from low-level keys. Use clipboard input for those languages.
3. **Dead keys** are composed manually with NFC and `ToUnicodeEx` with `0x04` so the foreground app's state is untouched; exotic layouts may still differ. Clipboard mode is the safe fallback.
4. **UIPI / elevated foreground apps**: a non-elevated low-level hook cannot observe input destined for a higher-integrity process. Use clipboard mode; GhostCode AI will not elevate.
5. **Password detection is best-effort**: custom controls may not expose `IsPassword`, and the check runs shortly after capture starts. Disable keyboard capture for password managers.
6. **Notifications** default to GhostCode’s own always-visible cards. The optional Windows system-toast mode can be suppressed by Focus Assist or per-app notification settings; use **Show test notification** in Settings to verify.
7. **Hotkey collisions** are reported, but another app can claim a combination after registration until the next re-register.
8. **402/429 are not retried automatically** by design; the user can retry manually after the quota window resets. 5xx errors retry with backoff.
9. **OpenAI-compatible only**: no native Anthropic/Gemini payload formats. Use a compatible gateway.
10. **Multi-file output** is clipboard text with `=== path ===` markers; GhostCode does not create files.
11. **Clipboard is global**: other applications can read it. This is how paste-ready code works.
12. **DPAPI scope** applies to custom-provider keys; Token Harbor keys rely on the environment/secret-file permissions. Someone running as the same Windows user could read that file.
13. **One-file startup** extracts to `%TEMP%` and starts slower than the one-folder build; some antivirus products may flag unsigned PyInstaller binaries. The source build is reproducible.
14. **No auto-update** is implemented.
15. **Caps Lock / Num Lock** translated in the background hook is best-effort; clipboard mode avoids the issue.
16. **Windows 11** was not physically available here; the manifest and Qt runtime target it.

---

## Architecture

```
main.py                     entry point, args, single-instance, logging, tray app
app/
  application.py            tray/window composition and lifecycle
  controller.py             workflow state machine; the only place that decides transitions
  state_manager.py          IDLE/LISTENING/PROCESSING/COMPLETED/ERROR rules
  single_instance.py        named mutex + local IPC (show / exit)
  selftest.py               headless diagnostics for dev and support
config/
  defaults.py               constants, default prompt, limits
  config_manager.py         Pydantic models, DPAPI persistence, atomic writes
core/
  hotkey_manager.py         RegisterHotKey worker thread + Qt signal bridge
  hotkey_spec.py            parser/formatter for hotkey strings
  keyboard_capture.py       session-scoped WH_KEYBOARD_LL, buffer, layout translation
  clipboard_manager.py      retrying native CF_UNICODETEXT access
  ai_client.py              async HTTP, retries, backoff, cancellation, errors, /models
  code_extractor.py         fence/multi-file/plain response extraction
  notification_manager.py   opt-in, sanitised notification policy
  privacy_manager.py        effective input mode and redaction
  secrets.py                Token Harbor key from env / git-ignored files
  logging_setup.py          rotating logs + secret filter
  worker.py                 QThread wrapper around the async client
providers/
  base.py                   provider/error abstraction and usage capture
  factory.py                selects Token Harbor vs generic provider
  openai_compatible.py      generic /chat/completions provider
  tokenharbor.py            hard free-model tokenharbor.ai provider
windows/
  native_api.py             ctypes bindings (hotkeys, hooks, clipboard, input, DPI)
  dpapi.py                  CryptProtectData / CryptUnprotectData
  password_detection.py     UI Automation IsPassword probe + background watch
  startup.py                HKCU Run entry (current user only)
ui/
  icons.py                  runtime-drawn ghost icons per state
  tray_manager.py           dynamic tray menu and notifications
  styles.py                 dark indigo theme
  settings_window.py        optional settings UI
  widgets/status_window.py  compact processing window
tests/                      unit + Windows integration + opt-in live desktop test
build/                      icon generation, manifest, version info, build/verify scripts
```

---

## Uninstall

1. Tray → **Open Settings → General**, uncheck **Start when I sign in**, save.
2. Tray → **Exit**.
3. Delete the EXE / release folder.
4. Optionally delete `%LOCALAPPDATA%\GhostCodeAI` (configuration, logs, and the optional `tokenharbor.key`).

No service, driver, installer, or machine-wide registry entry is left behind.

---

## License

MIT. See [LICENSE](LICENSE).
