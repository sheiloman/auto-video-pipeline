import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
import textwrap
import time
from pathlib import Path
import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path("output")
OUT_DIR.mkdir(exist_ok=True)

title = os.environ.get("VIDEO_TITLE", "Fakta Singkat").strip() or "Fakta Singkat"
ratio = os.environ.get("VIDEO_RATIO", "9:16").strip()
voice = os.environ.get("VOICE_NAME", "id-ID-ArdiNeural").strip()
gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

ALLOWED_STYLES = {"edukasi", "storytelling", "promosi"}
style = os.environ.get("VIDEO_STYLE", "edukasi").strip().lower()
if style not in ALLOWED_STYLES:
    style = "edukasi"

try:
    target_duration = max(12, min(120, int(os.environ.get("VIDEO_DURATION", "30"))))
except ValueError:
    target_duration = 30

RATIO_MAP = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
width, height = RATIO_MAP.get(ratio, (1080, 1920))
is_vertical = height >= width

STYLE_GUIDES = {
    "edukasi": "Gaya edukasi: lugas, terstruktur, fokus fakta dan langkah praktis.",
    "storytelling": "Gaya storytelling: naratif, ada konflik/momen awal, perkembangan, dan refleksi.",
    "promosi": "Gaya promosi: hook tajam, menonjolkan manfaat/nilai, ditutup CTA yang jelas tanpa berlebihan.",
}

STYLE_COLORS = {
    "edukasi": (56, 189, 248),
    "storytelling": (251, 191, 36),
    "promosi": (52, 211, 153),
}


def run_cmd(cmd: list[str], label: str) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(f"=== GAGAL PADA: {label} ===")
        print("CMD:", " ".join(cmd))
        if proc.stdout:
            print("STDOUT:\n", proc.stdout[-2000:])
        if proc.stderr:
            print("STDERR:\n", proc.stderr[-3000:])
        raise RuntimeError(f"{label} gagal (exit code {proc.returncode})")
    return proc


def fallback_scenes(topic: str, seconds: int, script_style: str) -> list[tuple[str, str, str, str]]:
    if script_style == "storytelling":
        return [
            (
                "01 / AWAL KISAH",
                "Momen tak terduga",
                f"Awalnya banyak yang meremehkan {topic}, sampai satu kejadian mengubah cara pandang.",
                f"Moody cinematic storytelling scene about {topic}, warm shadows, film grain",
            ),
            (
                "02 / TITIK BALIK",
                "Pelajaran penting",
                f"Di situlah baru terasa bahwa konsistensi pada {topic} jauh lebih menentukan daripada niat sesaat.",
                f"Emotional turning point illustration related to {topic}, dramatic rim light",
            ),
            (
                "03 / PENUTUP",
                "Pesan yang tinggal",
                f"Kalau kamu sedang di fase yang sama soal {topic}, ceritakan pengalamanmu di komentar.",
                f"Reflective warm closing visual of {topic}, golden hour atmosphere",
            ),
        ]
    if script_style == "promosi":
        return [
            (
                "01 / HOOK",
                "Jangan lewatkan ini",
                f"Masih bingung cari solusi praktis untuk {topic}? Ini opsi yang paling masuk akal.",
                f"Bold commercial product style visual inspired by {topic}, high contrast studio lighting",
            ),
            (
                "02 / KEUNGGULAN",
                "Nilai paling terasa",
                f"Fokusnya jelas, hemat waktu, dan langsung menjawab kebutuhan utama dari {topic}.",
                f"Clean modern showcase graphic highlighting benefits of {topic}, vibrant accents",
            ),
            (
                "03 / CTA",
                "Ambil langkahnya",
                f"Simpan video ini dan hubungi atau cek detail {topic} sekarang sebelum kehabisan.",
                f"Energetic call-to-action visual for {topic}, inviting modern composition",
            ),
        ]
    if seconds <= 15:
        return [
            ("01 / PEMBUKA", "Fakta cepat", f"Fakta cepat tentang {topic}.", f"Clean educational illustration of {topic}, bright lighting"),
            ("02 / INTI", "Hal krusial", f"Poin utama {topic} sering terlewat.", f"Informative explainer diagram style for {topic}, crisp vector look"),
            ("03 / AKSI", "Simpan dulu", "Simpan video ini agar mudah diingat.", f"Minimalist summary visual for {topic}, high clarity"),
        ]
    return [
        ("01 / PEMBUKA", "Kenapa penting?", f"Tahukah kamu tentang {topic}? Mari bahas intinya secara singkat.", f"Editorial explainer illustration introducing {topic}"),
        ("02 / INTI", "Poin utama", f"Mulai dari dasar {topic}, lalu perhatikan detail kecil yang sering diabaikan.", f"Detailed instructional scene of {topic}, modern lighting"),
        ("03 / AKSI", "Ringkasan", f"Terapkan bertahap lalu bagikan ke teman yang butuh info {topic}.", f"Clean takeaway illustration for {topic}, balanced composition"),
    ]


def extract_json_array(raw: str) -> list[dict] | None:
    match = re.search(r"\[[\s\S]*\]", raw)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        return data if isinstance(data, list) and len(data) == 3 else None
    except Exception:
        return None


def generate_ai_script_scenes(topic: str, seconds: int, script_style: str) -> list[tuple[str, str, str, str]]:
    word_budget = max(30, int(round(seconds * 2.3)))
    guide = STYLE_GUIDES.get(script_style, STYLE_GUIDES["edukasi"])
    prompt = (
        f"Buat naskah video pendek bahasa Indonesia tentang: '{topic}'. "
        f"{guide} "
        f"Target durasi {seconds} detik (sekitar {word_budget} kata total). "
        "Kembalikan HANYA JSON array 3 objek (tanpa markdown) dengan keys: "
        "tag, heading, narration, image_prompt (bahasa Inggris untuk ilustrasi/foto). "
        "Pastikan narration mengalir natural untuk voice-over tanpa emoji."
    )

    raw_text = ""
    if gemini_key:
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=25,
            )
            if resp.status_code == 200:
                parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw_text = "".join(p.get("text", "") for p in parts)
        except Exception as exc:
            print(f"Gemini script error: {exc}")

    if not raw_text:
        try:
            resp = requests.post(
                "https://text.pollinations.ai/",
                json={
                    "messages": [
                        {"role": "system", "content": "Kamu penulis naskah video pendek. Jawab hanya JSON valid."},
                        {"role": "user", "content": prompt},
                    ],
                    "jsonMode": True,
                },
                timeout=30,
            )
            if resp.status_code == 200:
                raw_text = resp.text
        except Exception as exc:
            print(f"Pollinations text error: {exc}")

    parsed = extract_json_array(raw_text) if raw_text else None
    fb = fallback_scenes(topic, seconds, script_style)
    if not parsed:
        print("Memakai fallback naskah lokal.")
        return fb

    scenes: list[tuple[str, str, str, str]] = []
    for i in range(3):
        item = parsed[i] if isinstance(parsed[i], dict) else {}
        fb_tag, fb_head, fb_narr, fb_img = fb[i]
        tag = str(item.get("tag") or fb_tag).strip()[:24]
        heading = str(item.get("heading") or fb_head).strip()[:40]
        narration = re.sub(r"\s+", " ", str(item.get("narration") or fb_narr)).strip()
        img_prompt = str(item.get("image_prompt") or fb_img).strip()
        scenes.append((tag, heading, narration, img_prompt))
    return scenes


def generate_ai_image(prompt: str, w: int, h: int, dest_path: Path) -> bool:
    url_prompt = requests.utils.quote(prompt)
    seed = int(hashlib.md5(prompt.encode()).hexdigest()[:6], 16)
    url = f"https://image.pollinations.ai/p/{url_prompt}?width={w}&height={h}&seed={seed}&nologo=true&enhance=true"

    for attempt in range(3):
        try:
            resp = requests.get(url, timeout=40)
            if resp.status_code == 200 and len(resp.content) > 20000:
                dest_path.write_bytes(resp.content)
                return True
            time.sleep(2)
        except Exception as exc:
            print(f"Gambar AI percobaan {attempt + 1} gagal: {exc}")
            time.sleep(3)
    return False


def format_srt_time(sec: float) -> str:
    ms = int(round((sec - math.floor(sec)) * 1000))
    total = int(math.floor(sec))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(scenes: list[tuple[str, str, str, str]], total_sec: float, srt_path: Path) -> None:
    cues: list[str] = []
    max_chars = 28 if is_vertical else 44
    for _, _, narration, _ in scenes:
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", narration) if p.strip()] or [narration]
        for part in parts:
            wrapped = textwrap.wrap(part, width=max_chars) or [part]
            for i in range(0, len(wrapped), 2):
                cues.append("\n".join(wrapped[i : i + 2]))

    slot = total_sec / max(1, len(cues))
    blocks = []
    for idx, cue in enumerate(cues, start=1):
        start = 0.0 if idx == 1 else (idx - 1) * slot
        end = total_sec if idx == len(cues) else idx * slot
        blocks.append(f"{idx}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{cue}\n")
    srt_path.write_text("\n".join(blocks), encoding="utf-8")


def load_font(size: int, bold: bool = True):
    candidates = (
        ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
        if bold
        else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    )
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def overlay_text_on_image(img_path: Path, tag: str, dest_path: Path):
    accent = STYLE_COLORS.get(style, (56, 189, 248))
    with Image.open(img_path) as base:
        base = base.convert("RGBA")
        w, h = base.size
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay, "RGBA")

        pad_x = int(w * 0.08)
        top_y = int(h * (0.11 if is_vertical else 0.13))
        font_tag = load_font(int(min(w, h) * 0.03), bold=True)
        font_title = load_font(int(min(w, h) * 0.052), bold=True)

        card_h = int(h * (0.18 if is_vertical else 0.22))
        draw.rounded_rectangle(
            (pad_x - 12, top_y - 12, w - pad_x + 12, top_y + card_h),
            radius=24,
            fill=(15, 23, 42, 195),
            outline=accent + (140,),
            width=3,
        )
        draw.rounded_rectangle((pad_x + 12, top_y, pad_x + 320, top_y + 52), radius=26, fill=accent + (255,))
        draw.text((pad_x + 36, top_y + 11), tag, fill=(15, 23, 42, 255), font=font_tag)

        title_wrapped = textwrap.fill(title, width=18 if is_vertical else 30)
        draw.multiline_text((pad_x + 12, top_y + 72), title_wrapped, fill=(248, 250, 252, 255), font=font_title, spacing=10)

        Image.alpha_composite(base, overlay).convert("RGB").save(dest_path)


def build_animated_clip(img_path: Path, out_clip: Path, duration_sec: float, zoom_dir: int, fps: int = 24) -> None:
    frames = max(24, int(round(duration_sec * fps)))
    z_expr = f"1+0.07*on/{frames}" if zoom_dir > 0 else f"1.07-0.07*on/{frames}"
    vf = (
        f"zoompan=z='{z_expr}':"
        f"x='(iw-iw/zoom)*0.5+(iw*0.015)*sin(on/32)':"
        f"y='(ih-ih/zoom)*0.4+(ih*0.01)*cos(on/36)':"
        f"d={frames}:s={width}x{height}:fps={fps},setsar=1,format=yuv420p"
    )
    run_cmd(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(img_path),
            "-vf", vf, "-t", f"{duration_sec:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-an",
            str(out_clip),
        ],
        f"build_animated_clip({out_clip.name})",
    )


scenes = generate_ai_script_scenes(title, target_duration, style)
full_narration = " ".join(narr for _, _, narr, _ in scenes)

audio_path = OUT_DIR / "voice.mp3"
srt_path = OUT_DIR / "subtitles.srt"
merged_video = OUT_DIR / "merged_slides.mp4"
final_path = OUT_DIR / "final.mp4"


async def make_audio():
    comm = edge_tts.Communicate(full_narration, voice)
    await comm.save(str(audio_path))


asyncio.run(make_audio())

probe = run_cmd(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
    "ffprobe_audio",
)
audio_dur = max(1.0, float(probe.stdout.strip() or target_duration))
final_dur = max(float(target_duration), audio_dur)

write_srt(scenes, audio_dur, srt_path)

fade_dur = 0.6
num_scenes = len(scenes)
total_overlap = fade_dur * (num_scenes - 1)
clip_dur = max(4.0, (final_dur + total_overlap) / num_scenes)

scale_w, scale_h = int(width * 1.15), int(height * 1.15)
clip_paths: list[Path] = []

for idx, (tag, _, _, img_prompt) in enumerate(scenes):
    raw_ai_p = OUT_DIR / f"raw_ai_{idx + 1}.png"
    img_p = OUT_DIR / f"slide_{idx + 1}.png"
    clip_p = OUT_DIR / f"clip_{idx + 1}.mp4"

    if not generate_ai_image(img_prompt, scale_w, scale_h, raw_ai_p):
        Image.new("RGB", (scale_w, scale_h), (24, 24, 37)).save(raw_ai_p)

    overlay_text_on_image(raw_ai_p, tag, img_p)
    build_animated_clip(img_p, clip_p, clip_dur, zoom_dir=(1 if idx % 2 == 0 else -1), fps=24)
    clip_paths.append(clip_p)

offset_1 = max(0.5, clip_dur - fade_dur)
offset_2 = max(offset_1 + 0.5, (clip_dur * 2) - (fade_dur * 2))

filter_complex = (
    "[0:v]fps=24,format=yuv420p[v0];"
    "[1:v]fps=24,format=yuv420p[v1];"
    "[2:v]fps=24,format=yuv420p[v2];"
    f"[v0][v1]xfade=transition=fade:duration={fade_dur}:offset={offset_1:.3f}[x01];"
    f"[x01][v2]xfade=transition=fade:duration={fade_dur}:offset={offset_2:.3f},format=yuv420p[vout]"
)

run_cmd(
    [
        "ffmpeg", "-y",
        "-i", str(clip_paths[0]), "-i", str(clip_paths[1]), "-i", str(clip_paths[2]),
        "-filter_complex", filter_complex, "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        str(merged_video),
    ],
    "xfade_merge",
)

srt_escaped = str(srt_path).replace("\\", "/").replace(":", "\\:")
if ratio == "9:16":
    font_size, margin_v = 13, 220
elif ratio == "1:1":
    font_size, margin_v = 14, 110
else:
    font_size, margin_v = 16, 65

sub_style = (
    f"PlayResX={width},PlayResY={height},"
    f"FontName=DejaVu Sans,FontSize={font_size},"
    f"Alignment=2,MarginL=60,MarginR=60,MarginV={margin_v},"
    f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
    f"BorderStyle=3,Outline=1.5,Shadow=0,Spacing=0"
)

r, g, b = STYLE_COLORS.get(style, (56, 189, 248))
bar_hex = f"0x{r:02x}{g:02x}{b:02x}@0.95"
bar_h = 8
vf_final = (
    f"drawbox=x=0:y=ih-{bar_h}:w='iw*min(t/{final_dur:.2f},1)':h={bar_h}:color={bar_hex}:t=fill,"
    f"subtitles='{srt_escaped}':force_style='{sub_style}',format=yuv420p"
)

run_cmd(
    [
        "ffmpeg", "-y",
        "-i", str(merged_video), "-i", str(audio_path),
        "-vf", vf_final, "-map", "0:v:0", "-map", "1:a:0",
        "-t", f"{final_dur:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        str(final_path),
    ],
    "final_render",
)
