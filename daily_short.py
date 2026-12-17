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


def generate_story(state, retries=3):
    pending = state.get("pending_part2")
    used = state.get("used_titles", [])

    if pending:
        prompt = (
            f"Write PART 2 (the full resolution) of this real US horror, criminal, or ghost case: '{pending['title']}'. "
            f"Part 1 left off at: {pending['cliffhanger']}. "
            "Length: 140-165 words so it lasts ~55-65 seconds. "
            "Tone: dark, serious, grounded human storytelling—NO cheesy AI cliches like 'little did they know' or 'shivers down my spine'. "
            "Structure: (1) Immediate 1-line hook picking up the tension, (2) Body revealing what happened next, "
            "(3) A real shocking plot twist, (4) A final haunting detail that lingers. "
            "Provide 8 visual prompts in exact chronological order matching each beat of the narration so a child can tell what is happening visually. "
            "Return ONLY valid JSON: "
            '{"title": "' + pending["title"] + ' (Part 2)", '
            '"part": 2, '
            '"script": "spoken narration only", '
            '"cliffhanger": "", '
            '"scenes": ["8 concrete visual prompts in order"]}'
        )
    else:
        avoid = f"Do NOT repeat: {used}" if used else "Pick a fresh real case."
        prompt = (
            "Pick ONE real US horror incident, recorded criminal case, documented ghost sighting, or famous American urban legend. "
            f"{avoid} "
            "Write PART 1 of a 2-part story (140-165 words, ~55-65 seconds). "
            "Tone: serious, calm, chilling human narration—NO cheesy AI phrasing. "
            "Structure: (1) Sharp 1-sentence hook in the first 2 seconds that grabs attention, "
            "(2) Body telling the real incident step by step, "
            "(3) An early plot twist in Part 1, "
            "(4) End with a suspenseful cliffhanger teasing what comes in Part 2. "
            "Provide 8 concrete visual prompts in exact chronological order matching each beat of the script. "
            "Return ONLY valid JSON: "
            '{"title": "Short 4-6 word title", '
            '"part": 1, '
            '"script": "spoken narration only", '
            '"cliffhanger": "exact last 2 sentences", '
            '"scenes": ["8 concrete visual prompts in order"]}'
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
    for i, scene_prompt in enumerate(scenes[:8]):
        full_prompt = f"cinematic dark realistic scene, clear subject, dramatic shadows, vertical 9:16, {scene_prompt}"
        encoded = urllib.parse.quote(full_prompt)
        out_path = f"scene_{i}.jpg"
        downloaded = False

        for attempt in range(1, retries + 1):
            seed = int(time.time()) + i * 17 + attempt
            url = f"https://image.pollinations.ai/prompt/{encoded}?width=1080&height=1920&nologo=true&seed={seed}"
            try:
                resp = requests.get(url, timeout=60)
                if resp.status_code == 503 and attempt < retries:
                    time.sleep(attempt * 3)
                    continue
                resp.raise_for_status()
                if len(resp.content) < 4096:
                    raise RuntimeError("Empty image")
                with open(out_path, "wb") as f:
                    f.write(resp.content)
                downloaded = True
                break
            except Exception:
                if attempt < retries:
                    time.sleep(attempt * 3)

        if not downloaded:
            make_fallback_image(out_path, i)

        paths.append(out_path)
    return paths


def make_short_srt(script_text, total_dur, srt_path="subs.srt"):
    words = re.findall(r"\S+", script_text)
    if not words:
        return
    chunks = [" ".join(words[i : i + 3]) for i in range(0, len(words), 3)]
    step = (total_dur - 0.3) / len(chunks)
    lines = []
    for idx, chunk in enumerate(chunks):
        start = max(0.0, idx * step)
        end = max(start + 0.25, min(total_dur, (idx + 1) * step - 0.04))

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
    return float(out.decode().strip()) + 0.4


def build_video(script_text, image_paths):
    with open("script.txt", "w", encoding="utf-8") as f:
        f.write(script_text)

    subprocess.run(
        [
            "edge-tts",
            "--voice",
            "en-US-AndrewNeural",
            "--rate=+2%",
            "--pitch=-11Hz",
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
    scare_time = max(2.0, total_dur * 0.74)

    clips = []
    for i, img in enumerate(image_paths[:8]):
        clip = f"clip_{i}.mp4"
        frames = max(1, int(seg_dur * 24))
        zoom_expr = "min(zoom+0.0015,1.20)" if i % 2 == 0 else "if(eq(on,1),1.16,max(1.0,zoom-0.0015))"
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
                f"eq=contrast=1.15:brightness=-0.03,vignette=PI/4.5",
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
        f"[0:v]drawbox=x=0:y=0:w=iw:h=ih:color=white@0.8:t=fill:enable='between(t,{scare_time:.2f},{scare_time+0.12:.2f})',"
        f"subtitles=subs.srt:force_style='"
        f"FontName=DejaVu Sans,FontSize=10,Bold=1,"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        f"BorderStyle=1,Outline=1.5,Shadow=1,"
        f"Alignment=2,MarginV=80,MarginL=70,MarginR=70'[v];"
        f"[2:a]volume=0.13[drone];"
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
        log_event("start", "info", "8-Scene Serious Horror 2-Part pipeline started.")
        state = load_state()
        story = generate_story(state)
        title = story["title"]
        script = story["script"]
        scenes = story["scenes"]

        log_event("script", "ok", f"TITLE: {title}\n\n{script}")
        images = fetch_scene_images(scenes)
        build_video(script, images)
        log_event("render", "ok", f"Rendered {title} with {len(images)} scenes.")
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
