import json
import os
import subprocess
import time
import urllib.parse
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


def load_state():
    if os.path.exists(HISTORY_FILE):
        raw = json.load(open(HISTORY_FILE))
        if isinstance(raw, list):
            return {"used_titles": raw, "pending_part2": None}
        return raw
    return {"used_titles": [], "pending_part2": None}


def save_state(state):
    state["used_titles"] = state.get("used_titles", [])[-60:]
    json.dump(state, open(HISTORY_FILE, "w"), indent=2)


def generate_story(state, retries=3):
    pending = state.get("pending_part2")
    used = state.get("used_titles", [])

    if pending:
        prompt = (
            f"Write PART 2 (the chilling resolution/ending) of this real horror/true-crime/ghost "
            f"incident: '{pending['title']}'. "
            f"Part 1 ended with: {pending['cliffhanger']}. "
            "Length: 90-115 words, punchy US-audience YouTube Short narration. "
            "Include a brief climax moment for a jumpscare. "
            "Return ONLY valid JSON: "
            '{"title": "' + pending["title"] + ' (Part 2)", '
            '"part": 2, '
            '"script": "spoken narration only", '
            '"cliffhanger": "", '
            '"scenes": ["4 vivid dark photorealistic horror image prompts matching the exact characters, setting, and action in order"]}'
        )
    else:
        avoid = f"Do NOT repeat: {used}" if used else "Pick a fresh real case."
        prompt = (
            "Pick ONE real, chilling US horror incident, recorded criminal case, documented "
            "ghost sighting, or famous American urban legend. "
            f"{avoid} "
            "Write PART 1 of a 2-part viral YouTube Short (90-115 words). "
            "Start immediately with a terrifying hook. End Part 1 on a tense cliffhanger telling viewers to follow for Part 2. "
            "Return ONLY valid JSON: "
            '{"title": "Short 4-6 word title", '
            '"part": 1, '
            '"script": "spoken narration only", '
            '"cliffhanger": "exact last 2 sentences for continuity", '
            '"scenes": ["4 vivid dark photorealistic horror image prompts matching the exact characters, setting, and action in order"]}'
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
        resp = requests.post(url, json=payload, timeout=35)
        data = resp.json()
        if resp.status_code == 503 and attempt < retries:
            time.sleep(attempt * 5)
            continue
        if "error" in data:
            raise RuntimeError(f"Gemini API ({resp.status_code}): {data['error'].get('message', data['error'])}")
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        return json.loads(raw_text)


def make_fallback_image(out_path, index):
    palettes = ["0x1a0508", "0x080d1a", "0x140814", "0x0e0e0e"]
    color = palettes[index % len(palettes)]
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=1080x1920:d=1",
            "-vf",
            "geq=lum='p(X,Y)*(1-0.65*hypot(X-540,Y-960)/1100)':cb=128:cr=128,noise=alls=22:allf=t+u",
            "-frames:v",
            "1",
            out_path,
        ],
        check=True,
    )


def fetch_scene_images(scenes, retries=3):
    paths = []
    for i, scene_prompt in enumerate(scenes[:4]):
        full_prompt = f"cinematic dark horror photography, eerie lighting, hyperrealistic, vertical 9:16, {scene_prompt}"
        encoded = urllib.parse.quote(full_prompt)
        out_path = f"scene_{i}.jpg"
        downloaded = False

        for attempt in range(1, retries + 1):
            seed = int(time.time()) + i * 10 + attempt
            url = f"https://image.pollinations.ai/prompt/{encoded}?width=1080&height=1920&nologo=true&seed={seed}"
            try:
                resp = requests.get(url, timeout=60)
                if resp.status_code == 503 and attempt < retries:
                    time.sleep(attempt * 4)
                    continue
                resp.raise_for_status()
                if len(resp.content) < 4096:
                    raise RuntimeError("Empty or invalid image response")
                with open(out_path, "wb") as f:
                    f.write(resp.content)
                downloaded = True
                break
            except Exception:
                if attempt < retries:
                    time.sleep(attempt * 4)

        if not downloaded:
            make_fallback_image(out_path, i)

        paths.append(out_path)
    return paths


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
    return float(out.decode().strip()) + 0.4


def build_video(script_text, image_paths):
    with open("script.txt", "w", encoding="utf-8") as f:
        f.write(script_text)

    subprocess.run(
        [
            "edge-tts",
            "--voice",
            "en-US-AndrewNeural",
            "--rate=+10%",
            "--pitch=-7Hz",
            "--file",
            "script.txt",
            "--write-media",
            "voice.mp3",
            "--write-subtitles",
            "subs.srt",
        ],
        check=True,
    )

    total_dur = get_audio_duration("voice.mp3")
    seg_dur = total_dur / len(image_paths)
    scare_time = max(2.0, total_dur * 0.72)

    clips = []
    for i, img in enumerate(image_paths):
        clip = f"clip_{i}.mp4"
        frames = max(1, int(seg_dur * 24))
        zoom_expr = "min(zoom+0.0012,1.18)" if i % 2 == 0 else "if(eq(on,1),1.15,max(1.0,zoom-0.0012))"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                img,
                "-vf",
                f"scale=1200:2133:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"zoompan=z='{zoom_expr}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24,"
                f"eq=contrast=1.18:brightness=-0.05,vignette=PI/4",
                "-t",
                f"{seg_dur:.2f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                clip,
            ],
            check=True,
        )
        clips.append(clip)

    with open("clips.txt", "w") as f:
        for c in clips:
            f.write(f"file '{c}'\n")

    filter_complex = (
        f"[0:v]drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill:enable='between(t,{scare_time:.2f},{scare_time+0.12:.2f})',"
        f"subtitles=subs.srt:force_style='"
        f"FontName=DejaVu Sans,FontSize=14,Bold=1,"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        f"BorderStyle=1,Outline=2,Shadow=1,"
        f"Alignment=2,MarginV=120,MarginL=50,MarginR=50'[v];"
        f"[2:a]volume=0.14[drone];"
        f"[3:a]adelay={int(scare_time*1000)}|{int(scare_time*1000)},volume=0.45[scare];"
        f"[1:a][drone][scare]amix=inputs=3:duration=first:dropout_transition=2[a]"
    )

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            "clips.txt",
            "-i",
            "voice.mp3",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc='0.35*sin(2*PI*52*t)+0.25*sin(2*PI*56*t)':s=44100:d={total_dur:.2f}",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='0.9*sin(2*PI*(1800-1400*t)*t)*exp(-4*t)':s=44100:d=0.6",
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
        log_event("start", "info", "Real Horror 2-Part pipeline started.")
        state = load_state()
        story = generate_story(state)
        title = story["title"]
        script = story["script"]
        scenes = story["scenes"]

        log_event("script", "ok", f"TITLE: {title}\n\n{script}")
        images = fetch_scene_images(scenes)
        build_video(script, images)
        log_event("render", "ok", f"Rendered {title} with {len(images)} scenes + jumpscare.")
        send_video("output_short.mp4", caption=f"{title}\n\n{script}")

        if story.get("part") == 1:
            state["used_titles"].append(title)
            state["pending_part2"] = {
                "title": title,
                "cliffhanger": story.get("cliffhanger", script[-180:]),
            }
        else:
            state["pending_part2"] = None
        save_state(state)

        log_event("telegram_video", "ok", f"Sent {title} and updated history.json.")
    except Exception as e:
        log_event("pipeline", "error", str(e))


if __name__ == "__main__":
    main()
