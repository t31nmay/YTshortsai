import json
import os
import subprocess
import time
from datetime import datetime, timezone
import requests

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TG_BOT_TOKEN = os.environ["TG_BOT_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]
LOG_FILE = "run_log.json"


def log_event(step, status, detail=""):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "step": step,
        "status": status,
        "detail": detail,
    }
    data = json.load(open(LOG_FILE)) if os.path.exists(LOG_FILE) else []
    data.append(entry)
    json.dump(data, open(LOG_FILE, "w"), indent=2)
    requests.post(
        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
        json={
            "chat_id": TG_CHAT_ID,
            "text": f"[{status.upper()}] {step}\n{detail}"[:4000],
        },
        timeout=15,
    )


def generate_script(retries=3):
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Write a punchy 45-second YouTube Short script "
                            "(max 110 words) on a surprising tech or automation tip. "
                            "Return ONLY plain spoken narration."
                        )
                    }
                ]
            }
        ]
    }
    for attempt in range(1, retries + 1):
        resp = requests.post(url, json=payload, timeout=30)
        data = resp.json()
        if resp.status_code == 503 and attempt < retries:
            time.sleep(attempt * 5)
            continue
        if "error" in data:
            msg = data["error"].get("message", str(data["error"]))
            raise RuntimeError(f"Gemini API ({resp.status_code}): {msg}")
        candidates = data.get("candidates")
        if not candidates:
            raise RuntimeError(f"No candidates returned: {data}")
        return candidates[0]["content"]["parts"][0]["text"].strip()


def build_video(script_text):
    open("script.txt", "w").write(script_text)
    subprocess.run(
        [
            "edge-tts",
            "--voice",
            "en-US-ChristopherNeural",
            "--file",
            "script.txt",
            "--write-media",
            "voice.mp3",
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x0f172a:s=1080x1920:d=45",
            "-i",
            "voice.mp3",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "output_short.mp4",
        ],
        check=True,
    )


def send_video(video_path="output_short.mp4", caption=""):
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendVideo"
    with open(video_path, "rb") as video_file:
        resp = requests.post(
            url,
            data={
                "chat_id": TG_CHAT_ID,
                "caption": caption[:1024],
                "supports_streaming": "true",
            },
            files={"video": ("output_short.mp4", video_file, "video/mp4")},
            timeout=120,
        )
    result = resp.json()
    if not result.get("ok"):
        raise RuntimeError(f"Telegram sendVideo failed: {result}")


def main():
    try:
        log_event("start", "info", "Daily Short pipeline started.")
        script = generate_script()
        log_event("script", "ok", script)
        build_video(script)
        log_event("render", "ok", "Rendered output_short.mp4.")
        send_video("output_short.mp4", caption=script)
        log_event("telegram_video", "ok", "Sent output_short.mp4 to Telegram.")
    except Exception as e:
        log_event("pipeline", "error", str(e))


if __name__ == "__main__":
    main()
