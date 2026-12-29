# MirageCam

A local AI security camera for an Android phone or a PC. It detects objects live, sends alerts, saves clips and answers
questions about your day. The AI runs on your own device, and video leaves it only if you share it.

| Model | Job |
| --- | --- |
| **YOLOX** | Finds and follows objects live (80 everyday kinds, such as people, cars, dogs and bags) |
| **Mirage** | Describes each alert and reads text in view |
| **Needle** | Understands typed commands |
| **Whistle** | Understands spoken commands |

## Features

**Alerts**
- Choose which objects to be alerted about. Each alert has a sound, a snapshot and a Mirage description.
- **Stay time**: alert only when something stays 10 seconds to 5 minutes, and ignore people passing by.
- **Schedule**: the alarm turns on and off by itself, for example from 23:00 to 06:00.
- **Guard zone**: only react inside an area you draw.
- **Counting line**: count people or cars crossing in each direction, with an optional alert.
- **Notifications** on the phone with the snapshot, or on the PC through the browser.

**Clips**
- Save a 10-second MP4 when chosen objects appear, starting about 3 seconds before they are noticed.
- Play, share, download or delete them under **Saved clips**.

**Questions and commands**, typed or spoken
- "How many people came today?", "When did the last car arrive?", "Did any cars come last night?", "What happened today?", "When was it busiest yesterday?"
- "Watch for dogs", "Turn off the alarm", "What do you see right now?"

**More**
- **Look closer**: a full Mirage description with object masks and text reading (Latin letters only).
- **Event search**, for example `red car`.
- **Battery and heat saver**: slows down when the phone is hot or low on battery.
- Several cameras at once, IP cameras, and viewing from any device on the same Wi-Fi.

## Install on a PC (Windows)

Needs [Python](https://www.python.org/downloads/) 3.10 or newer. Clone the project, or use **Code > Download ZIP** on GitHub and extract it.

```powershell
git clone https://github.com/orailnoor/MirageCam.git
```

1. Double-click `setup-pc.bat` once.
2. Double-click `start-pc.bat` whenever you want to use it. The page opens by itself.

## Install on Android (64-bit phone)

Install these two apps from F-Droid (both from F-Droid, or they cannot work together):

- [Termux](https://f-droid.org/packages/com.termux/)
- [Termux:API](https://f-droid.org/packages/com.termux.api/), for notifications and the battery saver. Open it once and allow notifications.

Then run this once in Termux:

```sh
pkg install -y git
git clone https://github.com/orailnoor/MirageCam.git
cd MirageCam
bash setup-android.sh
```

Start it whenever you want to use it:

```sh
cd ~/MirageCam
bash start-android.sh
```

Open the first link it prints in Chrome on the phone and tap **Start this camera**.
Setup installs Ubuntu (proot-distro) if it is missing. Start it from Termux, not from inside Ubuntu, to get notifications and the battery saver.

## Update

Run `git pull`, then the setup command again, then start. Your events, clips and settings are kept.

## Three ways to use it

| Goal | How |
| --- | --- |
| Phone does everything | Run it on the phone, open the first link there. Watch from other devices with the second link. |
| Phone is the camera, PC does the AI | Run it on the PC, open the `https://` link on the phone, accept the certificate warning. |
| Phone screen off, or a real CCTV camera | Use **Add camera** with an MJPEG address. The Android app "IP Webcam" gives `http://127.0.0.1:8080/video`. |

With the first two, keep the camera page open and the screen on: Chrome pauses the camera in the background.

## Options

Add these after either start command: `--model nano` (faster), `--model tiny` (more accurate), `--port 8010`, `--local-only`.

## How some features behave

- **Alarm off** stops alerts and clips. The visit log continues, so questions still work. It stores only the object, camera and time, and can be turned off under **More settings**.
- **Schedule**: you can still use the alarm switch by hand. That lasts until the next scheduled change.
- **Visits are not unique people.** Someone who leaves and returns counts twice, and a group standing close together can be undercounted.
- **Questions with a colour** ("how many red cars") search the alert descriptions, so they cover only alerts.
- **Battery saver**, on automatic:

  | Speed | When |
  | --- | --- |
  | 3 pictures a second | 42 °C or hotter, or 20% battery or less |
  | 1 picture a second, no Mirage descriptions | 46 °C or hotter, or 10% battery or less |

  Battery level is ignored while charging. Clips have fewer frames while the saver is on.
- **Share** opens the share menu on `localhost` and `https://` links. On a plain `http://` link it downloads the clip instead.
- **PC notifications** need the MirageCam page to be open. Turn them on under **More settings**.

## Privacy and accuracy

- Mirage makes mistakes in names and text. Treat descriptions as hints. Alerts come from YOLOX.
- Links contain an access key. Anyone with the link on your network can watch. The plain `http://` link is not encrypted.
- Data is in `data` on a PC and `~/.miragecam/data` inside Ubuntu on Android. Git ignores it. The newest 1000 events, 300 clips and 90 days of visits are kept.
- Let people know when you record them, and follow your local rules.

## Problems

| Problem | Try |
| --- | --- |
| No phone notifications | Install Termux:API from F-Droid, allow its notifications, run `bash setup-android.sh`, start from Termux |
| The schedule runs at the wrong time | Check **Camera clock** under the schedule, then run setup again |
| Slow or hot phone | Use the default `nano` model, turn off **Let Mirage describe each event** |
| "Port is not available" | MirageCam is already running, or add `--port 8010` |
| Camera does not open on another device | Use the `https://` link |

## For developers

Run the tests with `python -m unittest discover tests` from the project's Python environment.

YOLOX models are by Megvii (Apache 2.0). Cactus models are Apache 2.0.
