# MapGab (English summary)

**A free, open-source, local ECU map analysis workbench with a local AI assistant** (user interface in French).

Drop an ECU read (`.bin`, Intel HEX, Motorola S19): MapGab identifies the ECU family, software and hardware numbers and
the vehicle, detects the maps (Bosch EDC15/16/17…) and **recognizes their role from their shape** (driver's wish, torque
limiter, smoke limiter, boost target and limit, rail pressure, injection duration). It then runs an **automatic review**
(file integrity, comparison with the original and previous version, risky changes, suggested fixes), prepares **stages**,
checks them on a **virtual dyno**, refines them **with your real logs**, and exports **WinOLS map packs (.kp)** and
**TunerPro XDF**. Everything runs on your PC — no file is sent to any cloud.

**It improves with every user**: anyone can share anonymous map *shapes* (dimensions, axis and value ranges, role — no
file, no address, no personal data) in `communaute/formes`, which help recognition for everybody.

> ⚠️ No warranty (GPL-3.0). You are solely responsible for what you write to an ECU. MapGab contains **no** DPF/EGR/
> AdBlue/catalyst removal features and will not accept them.

Install (Windows 10/11): **[download MapGab-Setup.exe](https://github.com/gabynox11/mapgab/releases/latest)**, double-click and follow the steps.
Python and all modules are included; the AI assistant (Ollama + qwen3:4b) is one checkbox. Windows may warn that the installer is
unsigned: click *More info → Run anyway*. Manual install (developers): Python 3.12+, `installer.bat`, then `lancer.bat`.
**Automatic updates**: on every start, MapGab checks GitHub for a new version, verifies it, backs up the replaced
files in `sauvegardes\mises_a_jour\` and installs it, then restarts. Your files, profiles and logs are never touched.
To opt out, create an empty `pas_de_mise_a_jour.txt` in the MapGab folder.

Screenshots: see the main [README](README.md). Contributions in English are welcome too — see [CONTRIBUER.md](CONTRIBUER.md).
