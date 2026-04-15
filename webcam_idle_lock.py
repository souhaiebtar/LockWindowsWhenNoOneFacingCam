from __future__ import annotations

import argparse
import ctypes
import sys
import time
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than 0")
    return parsed


def non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must be 0 or greater")
    return parsed


def non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must be 0 or greater")
    return parsed


@dataclass(frozen=True)
class AppConfig:
    idle_seconds: float
    no_face_seconds: float
    camera_warmup_seconds: float
    poll_interval: float
    frame_interval: float
    camera_index: int
    min_face_size: int


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Lock Windows when the system has been idle long enough and the webcam "
            "cannot detect a face."
        )
    )
    parser.add_argument(
        "--idle-seconds",
        type=positive_float,
        default=20.0,
        help="Seconds with no keyboard or mouse input before webcam checks start (default: 20).",
    )
    parser.add_argument(
        "--no-face-seconds",
        type=positive_float,
        default=3.0,
        help="Continuous seconds with no detected face before locking (default: 3).",
    )
    parser.add_argument(
        "--camera-warmup-seconds",
        type=non_negative_float,
        default=2.0,
        help=(
            "Seconds to let the webcam auto-adjust before the no-face timer starts "
            "(default: 2)."
        ),
    )
    parser.add_argument(
        "--poll-interval",
        type=positive_float,
        default=0.5,
        help="Seconds between idle-state and device-use checks (default: 0.5).",
    )
    parser.add_argument(
        "--frame-interval",
        type=positive_float,
        default=0.2,
        help="Seconds between webcam face-detection checks (default: 0.2).",
    )
    parser.add_argument(
        "--camera-index",
        type=non_negative_int,
        default=0,
        help="Webcam index passed to OpenCV VideoCapture (default: 0).",
    )
    parser.add_argument(
        "--min-face-size",
        type=non_negative_int,
        default=60,
        help="Minimum face size in pixels used by the detector (default: 60).",
    )
    return parser


def parse_args() -> AppConfig:
    args = build_parser().parse_args()
    if args.min_face_size == 0:
        raise SystemExit("--min-face-size must be greater than 0")
    return AppConfig(
        idle_seconds=args.idle_seconds,
        no_face_seconds=args.no_face_seconds,
        camera_warmup_seconds=args.camera_warmup_seconds,
        poll_interval=args.poll_interval,
        frame_interval=args.frame_interval,
        camera_index=args.camera_index,
        min_face_size=args.min_face_size,
    )


def ensure_windows() -> None:
    if sys.platform != "win32":
        raise SystemExit("This app only runs on Windows.")


ensure_windows()
USER32 = ctypes.windll.user32
KERNEL32 = ctypes.windll.kernel32
CAPABILITY_ACCESS_ROOT = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
)


class LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


USER32.GetLastInputInfo.argtypes = [ctypes.POINTER(LastInputInfo)]
USER32.GetLastInputInfo.restype = ctypes.c_bool
USER32.LockWorkStation.argtypes = []
USER32.LockWorkStation.restype = ctypes.c_bool
KERNEL32.GetTickCount64.argtypes = []
KERNEL32.GetTickCount64.restype = ctypes.c_ulonglong


@dataclass(frozen=True)
class CapabilityUse:
    capability: str
    app_id: str
    display_name: str


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def get_system_idle_seconds() -> float:
    info = LastInputInfo()
    info.cbSize = ctypes.sizeof(LastInputInfo)
    if not USER32.GetLastInputInfo(ctypes.byref(info)):
        raise ctypes.WinError()

    current_ticks = KERNEL32.GetTickCount64() & 0xFFFFFFFF
    elapsed_milliseconds = (current_ticks - info.dwTime) & 0xFFFFFFFF
    return elapsed_milliseconds / 1000.0


def lock_workstation() -> None:
    if not USER32.LockWorkStation():
        raise ctypes.WinError()


def normalize_non_packaged_app_id(path: str) -> str:
    return path.replace("/", "\\").replace("\\", "#").lower()


def build_ignored_capability_app_ids() -> set[str]:
    candidates = {sys.executable}

    executable_path = Path(sys.executable)
    candidates.add(str(executable_path))
    try:
        candidates.add(str(executable_path.resolve()))
    except OSError:
        pass

    return {normalize_non_packaged_app_id(candidate) for candidate in candidates}


IGNORED_CAPABILITY_APP_IDS = build_ignored_capability_app_ids()


def format_capability_display_name(app_id: str) -> str:
    if "#" in app_id:
        executable_path = app_id.replace("#", "\\")
        return Path(executable_path).name

    if "_" in app_id:
        return app_id.split("_", 1)[0]

    return app_id


def get_capability_timestamp(key: winreg.HKEYType, value_name: str) -> int:
    try:
        value, _ = winreg.QueryValueEx(key, value_name)
    except FileNotFoundError:
        return 0

    if not isinstance(value, int):
        raise RuntimeError(f"Unexpected registry value type for {value_name}.")
    return value


def collect_active_capability_use(
    capability: str,
    ignored_app_ids: set[str] | None = None,
) -> list[CapabilityUse]:
    ignored = ignored_app_ids or set()
    active_uses: list[CapabilityUse] = []
    capability_root = f"{CAPABILITY_ACCESS_ROOT}\\{capability}"

    def visit_registry_key(relative_path: str = "") -> None:
        registry_path = capability_root if not relative_path else f"{capability_root}\\{relative_path}"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_path) as key:
                last_used_start = get_capability_timestamp(key, "LastUsedTimeStart")
                last_used_stop = get_capability_timestamp(key, "LastUsedTimeStop")

                if relative_path and last_used_start > last_used_stop:
                    app_id = relative_path.rsplit("\\", 1)[-1]
                    normalized_app_id = app_id.lower()
                    if normalized_app_id not in ignored:
                        active_uses.append(
                            CapabilityUse(
                                capability=capability,
                                app_id=app_id,
                                display_name=format_capability_display_name(app_id),
                            )
                        )

                index = 0
                while True:
                    try:
                        child_name = winreg.EnumKey(key, index)
                    except OSError:
                        break

                    next_relative_path = child_name if not relative_path else f"{relative_path}\\{child_name}"
                    visit_registry_key(next_relative_path)
                    index += 1
        except FileNotFoundError:
            return

    visit_registry_key()
    return active_uses


def get_blocking_capability_use() -> tuple[CapabilityUse, ...]:
    active_uses: list[CapabilityUse] = []
    for capability in ("webcam", "microphone"):
        active_uses.extend(
            collect_active_capability_use(capability, ignored_app_ids=IGNORED_CAPABILITY_APP_IDS)
        )
    return tuple(active_uses)


def describe_capability_use(active_uses: tuple[CapabilityUse, ...]) -> str:
    descriptions = [f"{use.capability} by {use.display_name}" for use in active_uses]
    if len(descriptions) == 1:
        return descriptions[0]
    return ", ".join(descriptions[:-1]) + f" and {descriptions[-1]}"


class CameraUnavailableError(RuntimeError):
    pass


class FaceDetector:
    _FRONTAL_CASCADE_NAMES = (
        "haarcascade_frontalface_default.xml",
        "haarcascade_frontalface_alt.xml",
        "haarcascade_frontalface_alt2.xml",
    )
    _PROFILE_CASCADE_NAME = "haarcascade_profileface.xml"

    def __init__(self, camera_index: int, min_face_size: int) -> None:
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "OpenCV is not installed. Run 'python -m pip install -r requirements.txt'."
            ) from exc

        self._cv2: Any = cv2
        self._frontal_classifiers = [
            self._load_classifier(cv2, cascade_name)
            for cascade_name in self._FRONTAL_CASCADE_NAMES
        ]
        self._profile_classifier = self._load_classifier(cv2, self._PROFILE_CASCADE_NAME)
        self._camera = self._open_camera(cv2, camera_index)
        self._min_face_size = (min_face_size, min_face_size)

    def __enter__(self) -> "FaceDetector":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def close(self) -> None:
        if self._camera is not None:
            self._camera.release()
            self._camera = None

    def _load_classifier(self, cv2: Any, cascade_name: str) -> Any:
        cascade_path = Path(cv2.data.haarcascades) / cascade_name
        if not cascade_path.exists():
            raise FileNotFoundError(f"OpenCV Haar cascade not found at: {cascade_path}")

        classifier = cv2.CascadeClassifier(str(cascade_path))
        if classifier.empty():
            raise RuntimeError(f"Failed to load face cascade from: {cascade_path}")

        return classifier

    def _open_camera(self, cv2: Any, camera_index: int) -> Any:
        backend_candidates: list[tuple[str, int]] = []
        seen_backends: set[int] = set()
        for backend_name in ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY"):
            backend = getattr(cv2, backend_name, None)
            if backend is None or backend in seen_backends:
                continue
            seen_backends.add(backend)
            backend_candidates.append((backend_name, backend))

        attempted_backends: list[str] = []
        for backend_name, backend in backend_candidates:
            attempted_backends.append(backend_name)
            camera = cv2.VideoCapture(camera_index, backend)
            if not camera.isOpened():
                camera.release()
                continue

            if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
                camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if hasattr(cv2, "CAP_PROP_FRAME_WIDTH"):
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            if hasattr(cv2, "CAP_PROP_FRAME_HEIGHT"):
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            return camera

        attempted = ", ".join(attempted_backends) or "default backend"
        raise CameraUnavailableError(
            f"Unable to open webcam at index {camera_index}. Tried backends: {attempted}. "
            "Try a different --camera-index."
        )

    def _read_gray_frame(self) -> Any:
        if self._camera is None:
            raise RuntimeError("The webcam is already closed.")

        ok, frame = self._camera.read()
        if not ok or frame is None:
            raise CameraUnavailableError("Unable to read a frame from the webcam.")

        gray_frame = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2GRAY)
        return self._cv2.equalizeHist(gray_frame)

    def grab_frame(self) -> None:
        self._read_gray_frame()

    def _detect_with_classifier(self, gray_frame: Any, classifier: Any) -> bool:
        faces = classifier.detectMultiScale(
            gray_frame,
            scaleFactor=1.05,
            minNeighbors=4,
            minSize=self._min_face_size,
        )
        return len(faces) > 0

    def detect_face(self) -> bool:
        gray_frame = self._read_gray_frame()

        for classifier in self._frontal_classifiers:
            if self._detect_with_classifier(gray_frame, classifier):
                return True

        if self._detect_with_classifier(gray_frame, self._profile_classifier):
            return True

        mirrored_frame = self._cv2.flip(gray_frame, 1)
        return self._detect_with_classifier(mirrored_frame, self._profile_classifier)


def wait_until_system_idle(config: AppConfig) -> None:
    while True:
        if get_system_idle_seconds() >= config.idle_seconds:
            return
        time.sleep(config.poll_interval)


def wait_until_safe_to_check(config: AppConfig) -> bool:
    last_blocking_summary: str | None = None

    while True:
        if get_system_idle_seconds() < config.idle_seconds:
            if last_blocking_summary is not None:
                log("Input detected. Returning to idle monitoring.")
            return False

        active_uses = get_blocking_capability_use()
        if not active_uses:
            if last_blocking_summary is not None:
                log("Webcam and microphone are free. Resuming webcam face detection.")
            return True

        blocking_summary = describe_capability_use(active_uses)
        if blocking_summary != last_blocking_summary:
            log(f"Skipping lock checks while {blocking_summary} is in use.")
            last_blocking_summary = blocking_summary

        time.sleep(config.poll_interval)


def monitor_face_while_idle(config: AppConfig) -> bool:
    last_face_state: bool | None = None

    try:
        with FaceDetector(config.camera_index, config.min_face_size) as detector:
            log("Webcam check started. Any keyboard or mouse input will stop checking.")
            if config.camera_warmup_seconds > 0:
                log(
                    "Warming up webcam before face detection starts "
                    f"({config.camera_warmup_seconds:.1f} seconds)."
                )
                warmup_deadline = time.monotonic() + config.camera_warmup_seconds
                while time.monotonic() < warmup_deadline:
                    if get_system_idle_seconds() < config.idle_seconds:
                        log("Input detected. Stopping webcam check.")
                        return False

                    active_uses = get_blocking_capability_use()
                    if active_uses:
                        log(f"Stopping webcam check while {describe_capability_use(active_uses)} is in use.")
                        return False

                    detector.grab_frame()
                    time.sleep(min(config.frame_interval, 0.1))

            last_face_seen_at = time.monotonic()
            while True:
                if get_system_idle_seconds() < config.idle_seconds:
                    log("Input detected. Stopping webcam check.")
                    return False

                active_uses = get_blocking_capability_use()
                if active_uses:
                    log(f"Stopping webcam check while {describe_capability_use(active_uses)} is in use.")
                    return False

                face_detected = detector.detect_face()
                now = time.monotonic()

                if face_detected:
                    last_face_seen_at = now
                    if last_face_state is not True:
                        log("Face detected.")
                    last_face_state = True
                else:
                    if last_face_state is not False:
                        log("No face detected. Waiting briefly before locking.")
                    last_face_state = False
                    if now - last_face_seen_at >= config.no_face_seconds:
                        log("No face detected while the system remained idle. Locking Windows.")
                        lock_workstation()
                        return True

                time.sleep(config.frame_interval)
    except CameraUnavailableError as exc:
        log(f"Skipping this webcam check: {exc}")
        return False

    return False


def run_monitor(config: AppConfig) -> None:
    log(
        "Waiting for keyboard and mouse inactivity. "
        f"Webcam checks will start after {config.idle_seconds:.1f} seconds."
    )

    while True:
        wait_until_system_idle(config)
        if not wait_until_safe_to_check(config):
            continue

        log("Idle threshold reached. Starting webcam face detection.")
        locked = monitor_face_while_idle(config)
        if locked:
            log("Lock request sent. Waiting for the next idle period.")


def main() -> int:
    config = parse_args()
    try:
        run_monitor(config)
    except KeyboardInterrupt:
        log("Stopped by user.")
        return 130
    except (RuntimeError, OSError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr, flush=True)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
