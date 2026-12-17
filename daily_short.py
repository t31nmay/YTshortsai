import json
import os
import re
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


def generate_story(state, retries=5):
    pending = state.get("pending_part2")
    used = state.get("used_titles", [])

    if pending:
        prompt = (
            f"Write PART 2 (the unhinged payoff/resolution) of this brainrot story: '{pending['title']}'. "
            f"Part 1 left off at: {pending['cliffhanger']}. "
            "Length: 140-165 words (~45-55 seconds at fast brainrot storytelling speed). "
            "Tone: chaotic, deadpan-yet-hyperbolic internet brainrot storytelling, escalating absurdity, punchy lines. "
            "Provide 14 chronological visual prompts with exaggerated characters, surreal scenarios, and varied angles/POV (wide, close-up, low-angle, first-person POV). "
            "Return ONLY valid JSON: "
            '{"title": "' + pending["title"] + ' (Part 2)", '
            '"part": 2, '
            '"script": "spoken narration only", '
            '"cliffhanger": "", '
            '"scenes": ["14 chronological brainrot scene prompts with characters, scenario, and angle/POV"]}'
        )
    else:
        avoid = f"Do NOT repeat: {used}" if used else "Invent a fresh absurd brainrot saga."
        prompt = (
            "Create an original, hilarious, chaotic internet brainrot story (absurd boss fights, cursed routines, NPC/sigma/ohio-style escalation, surreal stakes). "
            f"{avoid} "
            "Write PART 1 of a 2-part story (140-165 words, ~45-55 seconds at fast storytelling speed). "
            "Structure: (1) Immediate wild 1-sentence hook in first 2 seconds, "
            "(2) Escalating absurd events step by step, "
            "(3) Ridiculous mid-story twist, "
            "(4) Cliffhanger cutting right before the climax for Part 2. "
            "Provide 14 chronological visual prompts with exaggerated characters, surreal scenarios, and varied angles/POV (wide, close-up, low-angle, first-person POV). "
            "Return ONLY valid JSON: "
            '{"title": "Short 4-6 word title", '
            '"part": 1, '
            '"script": "spoken narration only", '
            '"cliffhanger": "exact last 2 sentences", '
            '"scenes": ["14 chronological brainrot scene prompts with characters, scenario, and angle/POV"]}'
        )

    models = ["gemini-3.5-flash-lite", "gemini-2.5-flash"]
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    last_err = ""

    for model_name in models:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={GEMINI_API_KEY}"
        )
        for attempt in range(1, retries + 1):
            resp = requests.post(url, json=payload, timeout=35)
            data = resp.json()
            if resp.status_code == 503:
                last_err = f"Gemini API (503) on {model_name} (attempt {attempt}/{retries})"
                time.sleep(attempt * 6)
                continue
            if "error" in data:
                msg = data["error"].get("message", str(data["error"]))
                raise RuntimeError(f"Gemini API ({resp.status_code}) [{model_name}]: {msg}")
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            return json.loads(raw_text)

    raise RuntimeError(last_err or "Gemini API 503 across all retry attempts and models.")


def make_fallback_image(out_path, index):
    glow_colors = ["0xff2a85", "0x00e5ff", "0xffb703", "0x8338ec"]
    glow = glow_colors[index % len(glow_colors)]
    cx = 260 + ((index * 175) % 540)
    cy = 440 + ((index * 215) % 900)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x11091c:s=1080x1920:d=1",
            "-f",
            "lavfi",
            "-i",
            f"color=c={glow}:s=720x720:d=1",
            "-filter_complex",
            f"[1:v]gblur=sigma=110,format=rgba,colorchannelmixer=aa=0.55[beam];"
            f"[0:v][beam]overlay={cx}:{cy}:shortest=1,"
            f"noise=alls=25:allf=t+u,vignette=PI/3.8",
            "-frames:v",
            "1",
            out_path,
        ],
        check=True,
    )


def fetch_scene_images(scenes, retries=2):
    paths = []
    ai_count = 0
    headers = {"User-Agent": "Mozilla/5.0"}

    for i, scene_prompt in enumerate(scenes[:14]):
        full_prompt = (
            "1990s cel animation chaotic meme brainrot style, hand-painted cel shading, "
            "bold ink outlines, vibrant neon-retro lighting, expressive exaggerated faces, "
            f"90s film grain, vertical 9:16, {scene_prompt}"
        )
        encoded = urllib.parse.quote(full_prompt)
        out_path = f"scene_{i}.jpg"
        downloaded = False

        endpoints = [
            f"https://image.pollinations.ai/prompt/{encoded}?width=1080&height=1920&nologo=true&model=flux&seed={int(time.time()) + i * 23}",
            f"https://pollinations.ai/p/{encoded}?width=1080&height=1920&nologo=true&seed={int(time.time()) + i * 37}",
        ]

        for url in endpoints:
            if downloaded:
                break
            for attempt in range(1, retries + 1):
                try:
                    resp = requests.get(url, headers=headers, timeout=45)
                    ctype = resp.headers.get("Content-Type", "")
                    if resp.status_code == 200 and "image" in ctype and len(resp.content) > 5000:
                        with open(out_path, "wb") as f:
                            f.write(resp.content)
                        downloaded = True
                        ai_count += 1
                        break
                except Exception:
                    pass
                if attempt < retries:
                    time.sleep(2)

        if not downloaded:
            make_fallback_image(out_path, i)

        paths.append(out_path)
        time.sleep(1.5)

    return paths, ai_count


def make_short_srt(script_text, total_dur, srt_path="subs.srt"):
    words = re.findall(r"\S+", script_text)
    if not words:
        return
    chunks = [" ".join(words[i : i + 3]) for i in range(0, len(words), 3)]
    step = (total_dur - 0.2) / len(chunks)
    lines = []
    for idx, chunk in enumerate(chunks):
        start = max(0.0, idx * step)
        end = max(start + 0.2, min(total_dur, (idx + 1) * step - 0.03))

        def fmt(sec):
            h = int(sec // 3600)
            m = int((sec % 3600) // 60)
            s = int(sec % 60)
            ms = int((sec - int(sec)) * 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        lines.append(f"{idx + 1}\n{fmt(start)} --> {fmt(end)}\n{chunk}\n")
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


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
    return float(out.decode().strip()) + 0.3


def build_video(script_text, image_paths):
    with open("script.txt", "w", encoding="utf-8") as f:
        f.write(script_text)

    subprocess.run(
        [
            "edge-tts",
            "--voice",
            "en-US-GuyNeural",
            "--rate=+14%",
            "--pitch=+2Hz",
            "--file",
            "script.txt",
            "--write-media",
            "voice.mp3",
        ],
        check=True,
    )

    total_dur = get_audio_duration("voice.mp3")
    make_short_srt(script_text, total_dur, "subs.srt")

    num_clips = max(1, len(image_paths))
    seg_dur = total_dur / num_clips
    hit_time = max(1.5, total_dur * 0.75)

    clips = []
    for i, img in enumerate(image_paths[:14]):
        clip = f"clip_{i}.mp4"
        frames = max(1, int(seg_dur * 24))
        zoom_expr = "min(zoom+0.0028,1.28)" if i % 2 == 0 else "if(eq(on,1),1.22,max(1.0,zoom-0.0028))"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                img,
                "-vf",
                f"scale=1240:2204:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"zoompan=z='{zoom_expr}':d={frames}:x='iw/2-(iw/zoom/2)+55*sin(on/8)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24,"
                f"eq=contrast=1.22:saturation=1.25:brightness=0.02,noise=alls=18:allf=t+u,vignette=PI/4.0",
                "-t",
                f"{seg_dur:.2f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "28",
                "-maxrate",
                "2200k",
                "-bufsize",
                "4400k",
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
        f"[0:v]drawbox=x=0:y=0:w=iw:h=ih:color=white@0.75:t=fill:enable='between(t,{hit_time:.2f},{hit_time+0.10:.2f})',"
        f"subtitles=subs.srt:force_style='"
        f"FontName=DejaVu Sans,FontSize=8,Bold=1,"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        f"BorderStyle=1,Outline=1.5,Shadow=1,"
        f"Alignment=10,MarginL=80,MarginR=80'[v];"
        f"[1:a]volume=2.3[voice];"
        f"[2:a]volume=0.07[pulse];"
        f"[3:a]adelay={int(hit_time*1000)}|{int(hit_time*1000)},volume=0.45[boom];"
        f"[voice][pulse][boom]amix=inputs=3:duration=first:dropout_transition=2[a]"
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
            f"aevalsrc='0.3*sin(2*PI*65*t)+0.2*sin(2*PI*130*t)':s=44100:d={total_dur:.2f}",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='0.9*sin(2*PI*(140-90*t)*t)*exp(-4.5*t)':s=44100:d=0.5",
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
            "-crf",
            "28",
            "-maxrate",
            "2500k",
            "-bufsize",
            "5000k",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "output_short.mp4",
        ],
        check=True,
    )


def send_video(video_path="output_short.mp4", caption=""):
    with open(video_path, "rb") as video_file:
        resp = requests.post(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendVideo",
            data={
                "chat_id": TG_CHAT_ID,
                "caption": caption[:1024],
                "supports_streaming": "true",
            },
            files={"video": ("output_short.mp4", video_file, "video/mp4")},
            timeout=120,
        )
    result = resp.json()
    if result.get("ok"):
        return

    if resp.status_code == 413 or result.get("error_code") == 413:
        with open(video_path, "rb") as doc_file:
            doc_resp = requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendDocument",
                data={
                    "chat_id": TG_CHAT_ID,
                    "caption": caption[:1024],
                },
                files={"document": ("output_short.mp4", doc_file, "video/mp4")},
                timeout=120,
            )
        doc_result = doc_resp.json()
        if doc_result.get("ok"):
            return
        raise RuntimeError(f"Telegram sendDocument failed after 413: {doc_result}")

    raise RuntimeError(f"Telegram sendVideo failed: {result}")


def main():
    try:
        log_event("start", "info", "Brainrot Story Shorts pipeline started.")
        state = load_state()
        story = generate_story(state)
        title = story["title"]
        script = story["script"]
        scenes = story["scenes"]

        log_event("script", "ok", f"TITLE: {title}\n\n{script}")
        images, ai_count = fetch_scene_images(scenes)
        build_video(script, images)
        size_mb = os.path.getsize("output_short.mp4") / (1024 * 1024)
        log_event("render", "ok", f"Rendered {title} ({ai_count}/14 brainrot scenes, {size_mb:.1f} MB).")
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
