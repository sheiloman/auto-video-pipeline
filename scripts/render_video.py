import asyncio
import math
import os
import re
import subprocess
import textwrap
from pathlib import Path
import edge_tts
from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path("output")
OUT_DIR.mkdir(exist_ok=True)

title = os.environ.get("VIDEO_TITLE", "Fakta Singkat").strip() or "Fakta Singkat"
ratio = os.environ.get("VIDEO_RATIO", "9:16").strip()
voice = os.environ.get("VOICE_NAME", "id-ID-ArdiNeural").strip()

try:
    target_duration = max(10, min(120, int(os.environ.get("VIDEO_DURATION", "30"))))
except ValueError:
    target_duration = 30

RATIO_MAP = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
width, height = RATIO_MAP.get(ratio, (1080, 1920))

def build_script(topic: str, seconds: int) -> str:
    if seconds <= 15:
        return f"Fakta cepat tentang {topic}. Poin utamanya sering terlewat, jadi simpan video ini."
    if seconds <= 30:
        return (
            f"Tahukah kamu tentang {topic}? "
            f"Dalam tiga puluh detik, kita bahas alasan {topic} penting dipahami. "
            f"Mulai dari kebiasaan kecil, dampaknya terasa besar jika konsisten. "
            f"Bagikan ke temanmu yang butuh info ini."
        )
    return (
        f"Hari ini kita bahas {topic} secara ringkas. "
        f"Pertama, pahami konteks dasarnya agar tidak salah langkah. "
        f"Kedua, perhatikan detail kecil yang biasanya diabaikan pemula. "
        f"Ketiga, terapkan satu per satu sesuai kebutuhanmu. "
        f"Kalau kamu punya pengalaman soal {topic}, tulis di kolom komentar."
    )

def format_srt_time(sec: float) -> str:
    ms = int(round((sec - math.floor(sec)) * 1000))
    total = int(math.floor(sec))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def write_srt(text: str, total_sec: float, srt_path: Path) -> None:
    chunks = [c.strip() for c in re.split(r"(?<=[.!?])\s+", text) if c.strip()]
    if not chunks:
        chunks = [text]
    # Pecah kalimat panjang agar nyaman dibaca di layar HP
    lines_per_cue = []
    for ch in chunks:
        wrapped = textwrap.wrap(ch, width=38) or [ch]
        for i in range(0, len(wrapped), 2):
            lines_per_cue.append("\n".join(wrapped[i:i+2]))

    slot = total_sec / max(1, len(lines_per_cue))
    blocks = []
    for idx, cue in enumerate(lines_per_cue, start=1):
        start = idx - 1 == 0 and 0.0 or (idx - 1) * slot
        end = total_sec if idx == len(lines_per_cue) else idx * slot
        blocks.append(f"{idx}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{cue}\n")
    srt_path.write_text("\n".join(blocks), encoding="utf-8")

def load_font(size: int):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()

def make_gradient_bg(w: int, h: int) -> Image.Image:
    # Gambar gradien lebih besar agar efek pan/zoom tidak memperlihatkan tepi kosong
    canvas = Image.new("RGB", (w, h), (15, 23, 42))
    draw = ImageDraw.Draw(canvas)
    top = (15, 23, 42)
    bottom = (30, 58, 138)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(top[0] + (bottom[0] - top[0]) * t)
        g = int(top[1] + (bottom[1] - top[1]) * t)
        b = int(top[2] + (bottom[2] - top[2]) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    # Aksen judul di bagian atas
    font_title = load_font(54 if w <= h else 46)
    wrapped_title = textwrap.fill(title, width=22 if w <= h else 36)
    draw.multiline_text((72, 120), wrapped_title, fill=(248, 250, 252), font=font_title, spacing=12)
    return canvas

script_text = build_script(title, target_duration)
audio_path = OUT_DIR / "voice.mp3"
srt_path = OUT_DIR / "subtitles.srt"
bg_path = OUT_DIR / "bg.png"
final_path = OUT_DIR / "final.mp4"

async def make_audio():
    comm = edge_tts.Communicate(script_text, voice)
    await comm.save(str(audio_path))

asyncio.run(make_audio())

# Cek durasi audio asli; jika lebih pendek dari target, sesuaikan agar tidak terpotong aneh
probe = subprocess.run(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
    capture_output=True, text=True, check=True
)
audio_dur = max(1.0, float(probe.stdout.strip() or target_duration))
final_dur = max(target_duration, audio_dur) if audio_dur > target_duration else target_duration

write_srt(script_text, audio_dur, srt_path)

# Kanvas 1.2x untuk pergerakan zoompan halus
scale_w, scale_h = int(width * 1.2), int(height * 1.2)
bg_img = make_gradient_bg(scale_w, scale_h)
bg_img.save(bg_path)

fps = 30
total_frames = int(final_dur * fps)
srt_escaped = str(srt_path).replace("\\", "/").replace(":", "\\:")

vf = (
    f"zoompan=z='1+0.08*on/{max(1,total_frames)}':"
    f"x='(iw-iw/zoom)*0.5+(iw*0.04)*sin(on/45)':"
    f"y='(ih-ih/zoom)*0.35':d={total_frames}:s={width}x{height}:fps={fps},"
    f"subtitles='{srt_escaped}':force_style='FontName=DejaVu Sans,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=3,Outline=2,Shadow=1,MarginV=140',"
    f"format=yuv420p"
)

cmd = [
    "ffmpeg", "-y",
    "-loop", "1", "-i", str(bg_path),
    "-i", str(audio_path),
    "-filter_complex", f"[0:v]{vf}[v]",
    "-map", "[v]", "-map", "1:a",
    "-t", f"{final_dur:.2f}",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
    "-c:a", "aac", "-b:a", "128k",
    str(final_path),
]
subprocess.run(cmd, check=True)
