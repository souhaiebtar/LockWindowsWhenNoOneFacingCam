# Webcam Idle Lock for Windows

This app waits until the mouse has not moved for a configurable amount of time, then turns on the webcam and checks for a face. If no face is detected for a short continuous window, it locks Windows with the same workstation lock behavior as `Win + L`.

## Requirements

- Windows
- Python 3.10 or newer
- A working webcam

## Install

```powershell
python -m pip install -r requirements.txt
```

## Run

```powershell
python .\webcam_idle_lock.py --idle-seconds 20
```

## Main options

- `--idle-seconds`: how long the mouse must stay still before webcam checks start. Default: `20`.
- `--no-face-seconds`: how long no face must be detected before Windows locks. Default: `3`.
- `--camera-warmup-seconds`: how long the webcam gets to auto-adjust before the no-face timer starts. Default: `2`.
- `--camera-index`: webcam index if your main camera is not `0`.
- `--poll-interval`: mouse polling interval in seconds.
- `--frame-interval`: delay between webcam face checks in seconds.
- `--min-face-size`: minimum detected face size in pixels.

## Notes

- The webcam is only used after the mouse has been idle for the configured threshold.
- Face detection uses multiple OpenCV Haar cascades plus a short webcam warmup to improve detection after the camera first turns on.
- Move the mouse at any time to stop the webcam check and return to idle monitoring.
