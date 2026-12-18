GhostCode AI 1.0.0
==================

A tray-first AI coding agent for Windows. It captures a request only while the
tray icon is yellow, sends it to Token Harbor, returns code, and copies the
code to your clipboard. It never executes generated code and never requests
administrator rights.

Token Harbor is preconfigured:
  Base URL: https://tokenharbor.ai/v1
  Model:    deepseek-v4.1-flash:free   (free only, no paid fallback)

INSTALL (no administrator needed)
---------------------------------
1. Put GhostCodeAI.exe in a folder you own, for example:
     %LOCALAPPDATA%\Programs\GhostCodeAI\GhostCodeAI.exe
2. Provide your Token Harbor API key without putting it in the app folder:
     set TOKEN_HARBOR_API_KEY
   or create this file containing only the key:
     %LOCALAPPDATA%\GhostCodeAI\tokenharbor.key
   or point TOKEN_HARBOR_API_KEY_FILE at your own secret file.
3. Run the EXE. A ghost icon appears in the notification area (green = idle).
4. Right-click the icon -> Open Settings -> AI Provider.
   The base URL and free model are already set. Click "Test API connection".
5. Save. Press CTRL+SHIFT+G, type what you want, press CTRL+SHIFT+G again.
   Paste the generated code with CTRL+V.

CONFIGURE
---------
The default profile only permits:
  https://tokenharbor.ai/v1
  deepseek-v4.1-flash:free
Any other Token Harbor model is rejected; there is no fallback to a paid model.
The key is never written to config.json. It is read from the environment or a
local secret file. Custom OpenAI-compatible providers can still be configured;
their keys use Windows DPAPI.

Settings are stored in %LOCALAPPDATA%\GhostCodeAI\config.json.

HOTKEYS
-------
CTRL+SHIFT+G   start / finish listening
CTRL+SHIFT+X   cancel immediately
Both are configurable. A hotkey already used by another app is reported
clearly and the old hotkey stays active.

INPUT MODES
-----------
Keyboard capture  Default; hook is active only while the tray is yellow.
Clipboard input   Press the hotkey to send whatever is on the clipboard.
Selected text     Select text, press the hotkey; GhostCode copies it first.
Privacy -> "Disable keyboard capture" forces clipboard mode.

TRAY STATES
-----------
Green  idle / completed       Blue   request in flight
Yellow listening (capturing)  Red    error, with Retry available

NOTIFICATIONS
-------------
GhostCode shows its own notification cards above the taskbar by default, so
they work even when Windows notifications are disabled or Focus Assist is on.
Settings -> General sets the card duration (2-20 seconds), optional sound,
"Show test notification", and an option to use Windows system notifications
instead. System toasts depend on Windows per-app settings and app registration.

RESULT HISTORY / PREVIEW
------------------------
The tray's Recent Results submenu keeps the last 10 generated results in memory
for this session; copy any of them. Settings -> General can require a preview
before clipboard or selected text is sent. Nothing is sent until you press Send.
History is cleared on exit or from Privacy -> Clear result history.

MODEL CHECK
-----------
Settings -> AI Provider -> Check models calls GET /v1/models without spending a
chat request and verifies that the free Token Harbor model is listed.

TOKEN HARBOR QUOTA
------------------
401/403  invalid, revoked, or missing key.
402      free quota exhausted; shown clearly and not retried automatically.
429      rate limit / free quota; shown clearly and not retried automatically.
5xx      retried with bounded exponential backoff.
usage.total_tokens is shown when the provider returns it.

DATA / UNINSTALL
----------------
Config and logs: %LOCALAPPDATA%\GhostCodeAI
Token key file:  %LOCALAPPDATA%\GhostCodeAI\tokenharbor.key
Startup entry:   HKCU\Software\Microsoft\Windows\CurrentVersion\Run\GhostCodeAI
To uninstall: disable "Start with Windows" in Settings, Exit, delete the EXE,
then optionally delete %LOCALAPPDATA%\GhostCodeAI.

Self-test:  GhostCodeAI.exe --selftest
Shutdown:   GhostCodeAI.exe --shutdown
Settings:   GhostCodeAI.exe --settings
