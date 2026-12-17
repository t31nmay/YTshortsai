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
HISTORY_FILE = "history.json"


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


def load_history():
    if os.path.exists(HISTORY_FILE):
        return json.load(open(HISTORY_FILE))
    return []


def save_history(title):
    history = load_history()
    history.append(title)
    json.dump(history[-50:], open(HISTORY_FILE, "w"), indent=2)


def generate_script(retries=3):
    used = load_history()
    avoid_text = (
        f"Do NOT repeat or closely resemble any of these past topics: {used}"
        if used
        else "Pick a fresh, chilling topic."
    )
    prompt = (
        "Write a chilling, high-retention 50-second YouTube Short script "
        "(95 to 120 words) for a US audience. Theme: creepy true-sounding scary story, "
        "unexplained US mystery, dark forest encounter, or unsettling late-night glitch. "
        "Start immediately with a gripping 1-sentence hook. End with an eerie twist. "
        f"{avoid_text} "
        "Return ONLY valid JSON with two keys: "
        '{"title": "short 5-word title", "script": "plain spoken narration only"}'
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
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
        raw_text = candidates[0]["content"]["parts"][0]["text"].strip()
        parsed = json.loads(raw_text)
        return parsed["title"].strip(), parsed["script"].strip()


def get_audio_duration(audio_path):
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            audio_path,
        ]
    )
    return float(out.decode().strip()) + 0.5


def build_video(script_text):
    with open("script.txt", "w", encoding="utf-8") as f:
        f.write(script_text)

    # Generate deep suspenseful voiceover + synced SRT captions
    subprocess.run(
        [
            "edge-tts",
            "--voice",
            "en-US-AndrewNeural",
            "--rate=+8%",
            "--pitch=-6Hz",
            "--file",
            "script.txt",
            "--write-media",
            "voice.mp3",
            "--write-subtitles",
            "subs.srt",
        ],
        check=True,
    )

    duration = get_audio_duration("voice.mp3")

    # Generate eerie pulsing dark background + horror drone + bold centered captions
    filter_complex = (
        f"[0:v]vignette=PI/3.5,"
        f"noise=alls=14:allf=t+u,"
        f"eq=brightness='0.03*sin(2*PI*t/3)':contrast=1.25,"
        f"subtitles=subs.srt:force_style='"
        f"FontName=DejaVu Sans,FontSize=19,Bold=1,"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H0000008B,"
        f"BackColour=&H64000000,BorderStyle=1,Outline=2,Shadow=2,"
        f"Alignment=10,MarginL=40,MarginR=40'[v];"
        f"[2:a]volume=0.14[bg];"
        f"[1:a][bg]amix=inputs=2:duration=first:dropout_transition=2[a]"
    )

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x110508:s=1080x1920:d={duration}:r=24",
            "-i",
            "voice.mp3",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc='0.35*sin(2*PI*55*t)+0.25*sin(2*PI*58*t)+0.2*sin(2*PI*110*t)':s=44100:d={duration}",
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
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
        log_event("start", "info", "Scary Short pipeline started.")
        title, script = generate_script()
        log_event("script", "ok", f"TITLE: {title}\n\n{script}")
        build_video(script)
        log_event("render", "ok", f"Rendered full-length output_short.mp4 for: {title}")
        send_video("output_short.mp4", caption=f"{title}\n\n{script}")
        save_history(title)
        log_event("telegram_video", "ok", "Sent output_short.mp4 and updated history.json.")
    except Exception as e:
        log_event("pipeline", "error", str(e))


if __name__ == "__main__":
    main()
