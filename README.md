# DarkSec Chat for Cardputer Zero

A native client for the **same public room** at https://darksec.uk/chat.
This is an application installed on the stock Cardputer Zero Linux system;
it does not replace firmware or erase the microSD card.

Designed for the 320×170 screen. Uses Python, Pillow, Linux framebuffer and
evdev keyboard input. No browser, root runtime or background service.

## Install

Download the arm64 `.deb` from this project's Releases, copy it to the Zero,
then install with `sudo apt install ./darksec-chat_1.0.0_arm64.deb`.
Open **DarkSec Chat** in the launcher. First launch asks for a public handle.
Requires Wi-Fi and HTTPS access to darksec.uk.

The launcher user needs access to the framebuffer and keyboard (`video` and
`input` groups). If your image does not already provide this, an administrator
can run `sudo usermod -aG video,input "$USER"` on the Zero, then reboot.
The app honors `APPLAUNCH_LINUX_FBDEV_DEVICE` (default `/dev/fb0`).

## Controls

| Key | Action |
| --- | --- |
| Enter | Join / send |
| Tab | Change handle (Esc cancels) |
| Up / Down | Scroll history |
| Page Up / Page Down | Scroll one page |
| Ctrl+R | Reload history |
| Esc | Exit to launcher |

Handles are saved in `~/.config/darksec-chat/settings.json` (or under
`XDG_CONFIG_HOME`). Messages are fetched while the app runs, not saved to disk.
Up to 200 messages remain in memory. Text limit is 2,000 characters; handles
are limited to 30 characters. Sends have a two-second cooldown.

Connections use the OS CA trust store and certificate verification. Polling
reconnects automatically. A failed send restores the draft; **check history
before resending** because a lost HTTP response may still mean delivery.
Posts are never retried automatically. Handles and messages are public;
this app does not sign in to accounts or request an admin badge.
The service may reject reserved handles, moderate content, or rate-limit requests.
Server-provided visibility changes clear and refetch cached messages.

## Development

Install `python3-pil`, `python3-evdev` and `fonts-dejavu-core` on Debian.
For the optional desktop preview, also install `python3-pygame`.

```sh
python3 -m unittest discover -s tests -v
python3 src/chat.py --preview
python3 src/chat.py --screenshot screenshots/chat.png
python3 tools/build.py
```

The preview connects to the live public room; it only posts when you send.
The screenshot command is offline and explicitly labels sample data DEMO.
The package is tagged arm64 for the Cardputer store, with architecture-neutral
Python source and system-managed dependencies.

## Store submission

The current store is `CardputerZero/packages`. Publish using the official
`CardputerZero/AppBuilder` CLI from this directory:

```sh
/path/to/AppBuilder/czdev publish --deb build/darksec-chat_1.0.0_arm64.deb
```

Maintainers review first releases and require a short real-device video in
the submission PR. A submitted PR does not mean the app is already approved.
