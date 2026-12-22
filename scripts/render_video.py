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

THEMES = [
    {
        "tag": "01 / PEMBUKA",
        "top": (15, 23, 42),
        "bottom": (30, 58, 138),
        "accent": (56, 189, 248),
    },
    {
        "tag": "02 / POIN UTAMA",
        "top": (17, 24, 39),
        "bottom": (15, 118, 110),
        "accent": (45, 212, 191),
    },
    {
        "tag": "03 / KESIMPULAN",
        "top": (24, 24, 27),
        "bottom": (126, 34, 206),
        "accent": (232, 121, 249),
    },
]


def build_scenes(topic: str, seconds: int) -> list[tuple[str, str]]:
    if seconds <= 15:
        return [
            ("Fakta cepat", f"Fakta cepat tentang {topic}."),
            ("Inti penting", f"Hal utama dari {topic} sering terlewat."),
            ("Simpan & bagikan", "Simpan video ini agar mudah diingat."),
        ]
    if seconds <= 30:
        return [
            ("Kenapa ini penting?", f"Tahukah kamu tentang {topic}? Dalam tiga puluh detik kita bahas intinya."),
            ("Fokus konsistensi", f"Mulai dari kebiasaan kecil, dampak {topic} terasa besar jika konsisten."),
            ("Aksi cepat", "Bagikan ke temanmu yang butuh info ini."),
        ]
    return [
        ("Gambaran singkat", f"Hari ini kita bahas {topic} secara ringkas dan praktis."),
        ("Langkah utama", f"Pahami dasar {topic}, lalu perhatikan detail kecil yang sering diabaikan pemula."),
        ("Penutup", f"Terapkan bertahap, lalu tulis pengalamanmu soal {topic} di komentar."),
    ]


def format_srt_time(sec: float) -> str:
    ms = int(round((sec - math.floor(sec)) * 1000))
    total = int(math.floor(sec))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(scenes: list[tuple[str, str]], total_sec: float, srt_path: Path) -> None:
    cues: list[str] = []
    max_chars = 28 if is_vertical else 44
    for _, narration in scenes:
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
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def render_slide_image(w: int, h: int, theme: dict, heading: str, body: str, dest: Path) -> None:
    canvas = Image.new("RGB", (w, h), theme["top"])
    draw = ImageDraw.Draw(canvas)

    top = theme["top"]
    bottom = theme["bottom"]
    accent = theme["accent"]

    for y in range(h):
        t = y / max(1, h - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (w, y)], fill=color)

    r1 = int(min(w, h) * 0.28)
    draw.ellipse((w - r1, -r1 // 2, w + r1 // 2, r1), fill=(accent[0] // 4, accent[1] // 4, accent[2] // 4))
    draw.ellipse((-r1 // 2, h - r1, r1, h + r1 // 2), fill=(accent[0] // 5, accent[1] // 5, accent[2] // 5))

    pad_x = int(w * 0.08)
    top_y = int(h * (0.14 if is_vertical else 0.16))

    font_tag = load_font(int(min(w, h) * 0.032), bold=True)
    font_title = load_font(int(min(w, h) * 0.056), bold=True)
    font_body = load_font(int(min(w, h) * 0.038), bold=False)

    draw.rounded_rectangle((pad_x, top_y, pad_x + 310, top_y + 62), radius=14, fill=accent)
    draw.text((pad_x + 22, top_y + 14), theme["tag"], fill=(15, 23, 42), font=font_tag)

    title_wrapped = textwrap.fill(title, width=18 if is_vertical else 30)
    y_cursor = top_y + 105
    draw.multiline_text((pad_x, y_cursor), title_wrapped, fill=(248, 250, 252), font=font_title, spacing=14)

    bbox = draw.multiline_textbbox((pad_x, y_cursor), title_wrapped, font=font_title, spacing=14)
    line_y = bbox[3] + 28
    draw.rectangle((pad_x, line_y, pad_x + 200, line_y + 8), fill=accent)

    scene_text = f"{heading}: {body}"
    body_wrapped = textwrap.fill(scene_text, width=26 if is_vertical else 44)
    draw.multiline_text((pad_x, line_y + 38), body_wrapped, fill=(226, 232, 240), font=font_body, spacing=12)

    canvas.save(dest)


def build_slide_clip(img_path: Path, out_clip: Path, duration_sec: float, zoom_dir: int, fps: int = 24) -> None:
    frames = max(24, int(round(duration_sec * fps)))
    z_expr = f"1+0.09*on/{frames}" if zoom_dir > 0 else f"1.09-0.09*on/{frames}"

    vf = (
        f"zoompan=z='{z_expr}':"
        f"x='(iw-iw/zoom)*0.5+(iw*0.025)*sin(on/36)':"
        f"y='(ih-ih/zoom)*0.42':"
        f"d={frames}:s={width}x{height}:fps={fps},setsar=1,format=yuv420p"
    )
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(img_path),
        "-vf", vf,
        "-t", f"{duration_sec:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-an",
        str(out_clip),
    ]
    subprocess.run(cmd, check=True)


scenes = build_scenes(title, target_duration)
full_narration = " ".join(text for _, text in scenes)

audio_path = OUT_DIR / "voice.mp3"
srt_path = OUT_DIR / "subtitles.srt"
merged_video = OUT_DIR / "merged_slides.mp4"
final_path = OUT_DIR / "final.mp4"


async def make_audio():
    comm = edge_tts.Communicate(full_narration, voice)
    await comm.save(str(audio_path))


asyncio.run(make_audio())

probe = subprocess.run(
    [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ],
    capture_output=True, text=True, check=True,
)
audio_dur = max(1.0, float(probe.stdout.strip() or target_duration))
final_dur = max(float(target_duration), audio_dur)

write_srt(scenes, audio_dur, srt_path)

fade_dur = 0.6
num_scenes = len(scenes)
total_overlap = fade_dur * (num_scenes - 1)
clip_dur = max(4.0, (final_dur + total_overlap) / num_scenes)

scale_w, scale_h = int(width * 1.2), int(height * 1.2)
clip_paths: list[Path] = []

for idx, ((heading, body), theme) in enumerate(zip(scenes, THEMES)):
    img_p = OUT_DIR / f"slide_{idx + 1}.png"
    clip_p = OUT_DIR / f"clip_{idx + 1}.mp4"
    render_slide_image(scale_w, scale_h, theme, heading, body, img_p)
    build_slide_clip(img_p, clip_p, clip_dur, zoom_dir=(1 if idx % 2 == 0 else -1), fps=24)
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

subprocess.run(
    [
        "ffmpeg", "-y",
        "-i", str(clip_paths[0]),
        "-i", str(clip_paths[1]),
        "-i", str(clip_paths[2]),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        str(merged_video),
    ],
    check=True,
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

subprocess.run(
    [
        "ffmpeg", "-y",
        "-i", str(merged_video),
        "-i", str(audio_path),
        "-vf", f"subtitles='{srt_escaped}':force_style='{sub_style}',format=yuv420p",
        "-map", "0:v:0", "-map", "1:a:0",
        "-t", f"{final_dur:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        str(final_path),
    ],
    check=True,
)
