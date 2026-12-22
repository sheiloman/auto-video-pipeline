import asyncio
import os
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

RATIO_MAP = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
width, height = RATIO_MAP.get(ratio, (1080, 1920))

def build_script(topic: str) -> str:
    return (
        f"Tahukah kamu tentang {topic}? "
        f"Dalam waktu singkat, kita bahas poin penting dari {topic} "
        f"yang sering terlewat. Simpan video ini agar tidak lupa."
    )

script_text = build_script(title)
audio_path = OUT_DIR / "voice.mp3"
slide_path = OUT_DIR / "slide.png"
final_path = OUT_DIR / "final.mp4"

async def make_audio():
    comm = edge_tts.Communicate(script_text, voice)
    await comm.save(str(audio_path))

asyncio.run(make_audio())

# Buat gambar latar sesuai rasio
img = Image.new("RGB", (width, height), (15, 23, 42))
draw = ImageDraw.Draw(img)
font = ImageFont.load_default()
wrapped = textwrap.fill(title, width=28)
draw.text((80, height // 2 - 60), wrapped, fill=(248, 250, 252), font=font)
img.save(slide_path)

# Rakit video memakai FFmpeg sampai durasi audio selesai
cmd = [
    "ffmpeg", "-y",
    "-loop", "1", "-i", str(slide_path),
    "-i", str(audio_path),
    "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x0f172a,format=yuv420p",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
    "-c:a", "aac", "-b:a", "128k",
    "-shortest",
    str(final_path),
]
subprocess.run(cmd, check=True)
