import hashlib
import json
import math
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path

# Redam log C++ MediaPipe/TFLite agar stdout tetap 100% steril JSON
os.environ.setdefault("GLOG_minloglevel", "3")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

MODEL_PATH = Path(__file__).resolve().parent / "models" / "hand_landmarker.task"

FINGER_KEYS = ("thumb", "index", "middle", "ring", "pinky")
FINGER_NAMES_ID = {
    "thumb": "jempol",
    "index": "telunjuk",
    "middle": "jari tengah",
    "ring": "jari manis",
    "pinky": "kelingking",
}

# Peta bitmask (thumb, index, middle, ring, pinky) -> (kode_isyarat, label_ramah_biner)
SIGN_MAP = {
    (False, False, False, False, False): ("fist", "Kepalan (0)"),
    (True, False, False, False, False): ("thumbs_up", "Jempol / Setuju"),
    (False, True, False, False, False): ("point_one", "Tunjuk Satu"),
    (False, True, True, False, False): ("peace", "Peace / Dua"),
    (True, True, False, False, False): ("l_sign", "Isyarat L / Dua"),
    (False, True, False, False, True): ("rock_sign", "Metal / Rock"),
    (True, True, False, False, True): ("ily_sign", "ILY / Metal"),
    (True, False, False, False, True): ("shaka", "Shaka / Santai"),
    (False, True, True, True, False): ("three", "Tiga Jari"),
    (True, True, True, False, False): ("three_thumb", "Tiga Jari"),
    (False, True, True, True, True): ("four", "Empat Jari"),
    (True, True, True, True, True): ("open_palm", "Telapak Terbuka (5)"),
}

# Seluruh suku kata murni berasal dari huruf "ikbal", "iqkat", "katili" -> {a, b, i, k, l, q, t}
SOURCE_WORDS = ("ikbal", "iqkat", "katili")
STYLE_POOLS = {
    "singkat": (
        ("ik", "iq", "ka", "ti", "li", "ba", "la", "al", "il", "ki", "bi", "ta", "qi", "qa"),
        (2, 2),
        (4, 5),
    ),
    "klasik": (
        ("ik", "bal", "kat", "ka", "ti", "li", "bi", "la", "al", "il", "kal", "til", "tal", "bil", "bali", "kati"),
        (2, 3),
        (5, 8),
    ),
    "cyber": (
        ("iq", "qi", "qa", "qal", "qit", "kiq", "tiq", "liq", "biq", "kat", "kal", "bit", "kit", "ik"),
        (2, 3),
        (5, 8),
    ),
}

STYLE_ALIASES = {
    "cyber": "cyber",
    "futuristik": "cyber",
    "tech": "cyber",
    "klasik": "klasik",
    "classic": "klasik",
    "normal": "klasik",
    "singkat": "singkat",
    "pendek": "singkat",
    "short": "singkat",
}


def emit(status: str, digest: str, data: dict) -> None:
    print(json.dumps({"status": status, "digest": digest, "data": data}, ensure_ascii=False))


def int_arg(args: dict, key: str, default: int) -> int:
    val = args.get(key)
    if val is None or val == "":
        return default
    return int(val)


def dist2d(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def detect_finger_signature(landmarks) -> tuple[bool, bool, bool, bool, bool]:
    """
    Mengembalikan bitmask 5 jari (thumb, index, middle, ring, pinky)
    memakai geometri jarak Euclidean agar kebal rotasi tangan.
    """
    wrist = landmarks[0]
    pinky_mcp = landmarks[17]

    d_thumb_tip = dist2d(pinky_mcp, landmarks[4])
    d_thumb_ip = dist2d(pinky_mcp, landmarks[3])
    d_thumb_mcp = dist2d(pinky_mcp, landmarks[2])
    thumb_up = (d_thumb_tip > d_thumb_ip * 1.06) and (d_thumb_tip > d_thumb_mcp * 1.12)

    others = []
    for pip_idx, tip_idx in ((6, 8), (10, 12), (14, 16), (18, 20)):
        d_pip = dist2d(wrist, landmarks[pip_idx])
        d_tip = dist2d(wrist, landmarks[tip_idx])
        others.append(d_tip > (d_pip * 1.08))

    return (thumb_up, others[0], others[1], others[2], others[3])


def decode_signature(sig: tuple[bool, bool, bool, bool, bool]) -> tuple[int, str, str, dict, list[str]]:
    states = dict(zip(FINGER_KEYS, sig))
    count = sum(1 for raised in sig if raised)
    sign_code, sign_label = SIGN_MAP.get(sig, (f"custom_{count}_fingers", f"{count} Jari"))
    raised_id = [FINGER_NAMES_ID[k] for k, raised in states.items() if raised]
    return count, sign_code, sign_label, states, raised_id


def open_camera(camera_index: int, cv2):
    if sys.platform == "win32":
        cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if cap.isOpened():
            return cap
        cap.release()
    return cv2.VideoCapture(camera_index)


def run_tasks_api(frames_rgb: list) -> tuple[list[tuple], list[str], list[str]]:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision

    if not MODEL_PATH.is_file():
        raise RuntimeError(
            f"File model offline tidak ditemukan di '{MODEL_PATH}'. "
            "Unduh hand_landmarker.task ke folder models/ lalu coba lagi."
        )

    options = mp_vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_buffer=MODEL_PATH.read_bytes()),
        running_mode=mp_vision.RunningMode.IMAGE,
        num_hands=1,
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    signatures: list[tuple] = []
    handedness_votes: list[str] = []
    entropy_chunks: list[str] = []

    with mp_vision.HandLandmarker.create_from_options(options) as landmarker:
        for rgb in frames_rgb:
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            res = landmarker.detect(mp_image)
            if res.hand_landmarks:
                lm = res.hand_landmarks[0]
                signatures.append(detect_finger_signature(lm))
                entropy_chunks.append(
                    f"{lm[4].x:.5f},{lm[8].y:.5f},{lm[12].x:.5f},{lm[20].y:.5f}"
                )
                if res.handedness and res.handedness[0]:
                    cat = res.handedness[0][0]
                    label = getattr(cat, "category_name", None) or getattr(cat, "display_name", "Unknown")
                    handedness_votes.append(str(label))

    return signatures, handedness_votes, entropy_chunks


def run_legacy_api(frames_rgb: list) -> tuple[list[tuple], list[str], list[str]]:
    import mediapipe as mp

    signatures: list[tuple] = []
    handedness_votes: list[str] = []
    entropy_chunks: list[str] = []

    with mp.solutions.hands.Hands(
        static_image_mode=False,
        max_num_hands=1,
        min_detection_confidence=0.6,
        min_tracking_confidence=0.5,
    ) as hands:
        for rgb in frames_rgb:
            res = hands.process(rgb)
            if res.multi_hand_landmarks:
                lm = res.multi_hand_landmarks[0].landmark
                signatures.append(detect_finger_signature(lm))
                entropy_chunks.append(
                    f"{lm[4].x:.5f},{lm[8].y:.5f},{lm[12].x:.5f},{lm[20].y:.5f}"
                )
                if res.multi_handedness:
                    handedness_votes.append(res.multi_handedness[0].classification[0].label)

    return signatures, handedness_votes, entropy_chunks


def capture_hand_sign(camera_index: int = 0, sample_frames: int = 12) -> dict:
    import cv2
    import mediapipe as mp

    sample_frames = max(5, min(int(sample_frames), 30))
    cap = open_camera(int(camera_index), cv2)
    if not cap.isOpened():
        raise RuntimeError(
            f"Webcam index {camera_index} tidak bisa dibuka. "
            "Pastikan tidak sedang dipakai aplikasi lain."
        )

    frames_rgb: list = []
    try:
        for _ in range(5):
            cap.read()
            time.sleep(0.03)

        for _ in range(sample_frames):
            ok, frame = cap.read()
            if ok and frame is not None:
                frames_rgb.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            time.sleep(0.05)
    finally:
        cap.release()

    if hasattr(mp, "tasks") and MODEL_PATH.is_file():
        signatures, handedness_votes, entropy_chunks = run_tasks_api(frames_rgb)
    elif hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
        signatures, handedness_votes, entropy_chunks = run_legacy_api(frames_rgb)
    else:
        signatures, handedness_votes, entropy_chunks = run_tasks_api(frames_rgb)

    if not signatures:
        return {
            "hand_detected": False,
            "fingers": 0,
            "sign": "none",
            "sign_label": "Tidak ada tangan",
            "hand": None,
            "confidence": 0.0,
            "frames_detected": 0,
            "frames_total": sample_frames,
            "raised_fingers": [],
            "finger_states": {},
            "pose_seed": hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:16],
        }

    winner_sig, winner_count = Counter(signatures).most_common(1)[0]
    count, sign_code, sign_label, states, raised_id = decode_signature(winner_sig)
    hand_label = Counter(handedness_votes).most_common(1)[0][0] if handedness_votes else "Unknown"
    pose_seed = hashlib.sha256("|".join(entropy_chunks).encode()).hexdigest()[:16]

    return {
        "hand_detected": True,
        "fingers": count,
        "sign": sign_code,
        "sign_label": sign_label,
        "hand": hand_label,
        "confidence": round(winner_count / len(signatures), 2),
        "frames_detected": len(signatures),
        "frames_total": sample_frames,
        "raised_fingers": raised_id,
        "finger_states": states,
        "pose_seed": pose_seed,
    }


def forge_names(count: int, pose_seed: str, raw_style: str) -> tuple[str, list[str]]:
    style = STYLE_ALIASES.get(str(raw_style or "").strip().lower(), "klasik")
    pool, (min_parts, max_parts), (min_len, max_len) = STYLE_POOLS[style]

    rng = random.Random(int(pose_seed, 16) ^ hash(style))
    results: list[str] = []
    seen = set(SOURCE_WORDS)

    attempts = 0
    while len(results) < count and attempts < 120:
        attempts += 1
        k = rng.randint(min_parts, max_parts)
        candidate = "".join(rng.sample(pool, k=k))
        if min_len <= len(candidate) <= max_len and candidate not in seen:
            seen.add(candidate)
            results.append(candidate.capitalize())

    return style, results


def handle_ping(args: dict) -> None:
    text = str(args.get("text", ""))
    deps = {}
    for mod in ("cv2", "mediapipe"):
        try:
            loaded = __import__(mod)
            deps[mod] = getattr(loaded, "__version__", "installed")
        except Exception as exc:
            deps[mod] = f"missing ({exc})"

    model_ready = MODEL_PATH.is_file()
    deps_ready = all(not str(v).startswith("missing") for v in deps.values())
    ready = deps_ready and model_ready
    status_note = "engine & model OK" if ready else ("butuh Freeze deps" if not deps_ready else "butuh models/hand_landmarker.task")

    emit(
        "ok",
        f"hand_sense siap ({status_note}): {text}",
        {
            "echo": text,
            "engine_ready": ready,
            "model_ready": model_ready,
            "model_bytes": MODEL_PATH.stat().st_size if model_ready else 0,
            "modules": deps,
        },
    )


def handle_read_fingers(args: dict) -> None:
    res = capture_hand_sign(
        camera_index=int_arg(args, "camera_index", 0),
        sample_frames=int_arg(args, "sample_frames", 12),
    )
    if not res["hand_detected"]:
        emit("ok", "Tidak ada tangan terdeteksi di kamera. Dekatkan tangan lalu coba lagi.", res)
        return

    jari_txt = ", ".join(res["raised_fingers"]) if res["raised_fingers"] else "tidak ada jari terangkat"
    emit(
        "ok",
        f"Terdeteksi {res['fingers']} jari — isyarat {res['sign_label']} ({jari_txt}), tangan {res['hand']}, keyakinan {int(res['confidence']*100)}%.",
        res,
    )


def handle_finger_name_forge(args: dict) -> None:
    raw_style = args.get("style", "klasik")
    res = capture_hand_sign(
        camera_index=int_arg(args, "camera_index", 0),
        sample_frames=int_arg(args, "sample_frames", 12),
    )
    if not res["hand_detected"] or res["fingers"] == 0:
        emit(
            "ok",
            "Angkat 1 sampai 5 jari di depan kamera untuk menempa kombinasi nama.",
            {**res, "style": raw_style, "generated_names": []},
        )
        return

    style, names = forge_names(res["fingers"], res["pose_seed"], raw_style)
    emit(
        "ok",
        f"{res['fingers']} jari ({res['sign_label']}) -> {len(names)} nama gaya {style} dari ikbal/iqkat/katili: {', '.join(names)}.",
        {**res, "style": style, "source_words": list(SOURCE_WORDS), "generated_names": names},
    )


def main() -> None:
    try:
        req = json.load(sys.stdin)
        tool = req.get("tool", "")
        args = req.get("args", {}) or {}

        if tool == "ping":
            handle_ping(args)
        elif tool == "read_fingers":
            handle_read_fingers(args)
        elif tool == "finger_name_forge":
            handle_finger_name_forge(args)
        else:
            emit("error", f"Sub-tool tidak dikenal: {tool}", {"tool": tool})
    except Exception as exc:
        emit("error", f"Gagal menjalankan hand_sense: {exc}", {"error_type": type(exc).__name__})


if __name__ == "__main__":
    main()