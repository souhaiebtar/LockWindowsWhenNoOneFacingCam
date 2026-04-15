# Webcam Idle Lock for Windows

This app waits until there has been no keyboard or mouse input for a configurable amount of time, then turns on the webcam and checks for a face. If no face is detected for a short continuous window, it locks Windows with the same workstation lock behavior as `Win + L`.

## Requirements

- Windows
- Python 3.10 or newer
- A working webcam

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python .\webcam_idle_lock.py --idle-seconds 20
```

## Main options

- `--idle-seconds`: how long the keyboard and mouse must stay idle before webcam checks start. Default: `20`.
- `--no-face-seconds`: how long no face must be detected before Windows locks. Default: `3`.
- `--camera-warmup-seconds`: how long the webcam gets to auto-adjust before the no-face timer starts. Default: `2`.
- `--camera-index`: webcam index if your main camera is not `0`.
- `--poll-interval`: delay between idle-state and camera/mic usage checks in seconds.
- `--frame-interval`: delay between webcam face checks in seconds.
- `--min-face-size`: minimum detected face size in pixels.

## Notes

- The webcam is only used after the system has been idle for the configured threshold.
- Face detection uses multiple OpenCV Haar cascades plus a short webcam warmup to improve detection after the camera first turns on.
- The app checks Windows privacy usage data and skips locking while the webcam or microphone is already in use by apps such as Teams.
- Any keyboard or mouse input stops the webcam check and returns to idle monitoring.
