import asyncio
import hashlib
import math
import os
import re
import subprocess
import textwrap
from pathlib import Path
import edge_tts
from PIL import Image, ImageDraw, ImageFilter, ImageFont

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

TOPIC_THEMES = {
    "coffee": {
        "palette": [
            ((28, 20, 16), (92, 53, 34), (251, 191, 36)),
            ((38, 27, 21), (120, 72, 42), (253, 224, 71)),
            ((24, 24, 27), (120, 53, 15), (245, 158, 11)),
        ],
        "icon": "cup",
    },
    "finance": {
        "palette": [
            ((9, 24, 38), (15, 118, 110), (52, 211, 153)),
            ((12, 28, 44), (21, 128, 61), (134, 239, 172)),
            ((15, 23, 42), (30, 64, 175), (96, 165, 250)),
        ],
        "icon": "chart",
    },
    "tech": {
        "palette": [
            ((10, 15, 36), (67, 56, 202), (56, 189, 248)),
            ((15, 23, 42), (109, 40, 217), (192, 132, 252)),
            ((9, 24, 38), (8, 145, 178), (103, 232, 249)),
        ],
        "icon": "nodes",
    },
    "health": {
        "palette": [
            ((10, 34, 32), (13, 148, 136), (110, 231, 183)),
            ((16, 38, 29), (22, 163, 74), (187, 247, 208)),
            ((15, 23, 42), (2, 132, 199), (125, 211, 252)),
        ],
        "icon": "pulse",
    },
    "default": {
        "palette": [
            ((15, 23, 42), (30, 58, 138), (56, 189, 248)),
            ((17, 24, 39), (15, 118, 110), (45, 212, 191)),
            ((24, 24, 27), (126, 34, 206), (232, 121, 249)),
        ],
        "icon": "badge",
    },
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


def detect_topic_key(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ("kopi", "coffee", "espresso", "cafe", "martabak", "kuliner", "makanan")):
        return "coffee"
    if any(k in t for k in ("uang", "bisnis", "cuan", "saham", "investasi", "omzet", "keuangan", "hemat")):
        return "finance"
    if any(k in t for k in ("ai", "kode", "coding", "python", "aplikasi", "android", "tech", "data")):
        return "tech"
    if any(k in t for k in ("sehat", "tidur", "olahraga", "diet", "mental", "fokus", "kesehatan")):
        return "health"
    return "default"


def build_scenes(topic: str, seconds: int) -> list[tuple[str, str, str]]:
    if seconds <= 15:
        return [
            ("01 / PEMBUKA", "Fakta cepat", f"Fakta cepat tentang {topic}."),
            ("02 / INTI", "Hal krusial", f"Poin utama dari {topic} sering terlewat."),
            ("03 / AKSI", "Simpan dulu", "Simpan video ini agar mudah diingat."),
        ]
    if seconds <= 30:
        return [
            ("01 / PEMBUKA", "Kenapa ini penting?", f"Tahukah kamu tentang {topic}? Dalam tiga puluh detik kita bahas intinya."),
            ("02 / INTI", "Fokus konsistensi", f"Mulai dari kebiasaan kecil, dampak {topic} terasa besar jika konsisten."),
            ("03 / AKSI", "Bagikan", "Bagikan ke temanmu yang butuh info ini."),
        ]
    return [
        ("01 / PEMBUKA", "Gambaran singkat", f"Hari ini kita bahas {topic} secara ringkas dan praktis."),
        ("02 / INTI", "Langkah utama", f"Pahami dasar {topic}, lalu perhatikan detail kecil yang sering diabaikan pemula."),
        ("03 / AKSI", "Penutup", f"Terapkan bertahap, lalu tulis pengalamanmu soal {topic} di komentar."),
    ]


def format_srt_time(sec: float) -> str:
    ms = int(round((sec - math.floor(sec)) * 1000))
    total = int(math.floor(sec))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(scenes: list[tuple[str, str, str]], total_sec: float, srt_path: Path) -> None:
    cues: list[str] = []
    max_chars = 28 if is_vertical else 44
    for _, _, narration in scenes:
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


def draw_vector_icon(draw: ImageDraw.ImageDraw, kind: str, cx: int, cy: int, size: int, accent: tuple, fg: tuple):
    r = size // 2
    accent_rgba = accent + (255,)
    fg_rgba = fg + (255,)
    ring_rgba = (255, 255, 255, 34)

    draw.ellipse((cx - r - 14, cy - r - 14, cx + r + 14, cy + r + 14), fill=ring_rgba, outline=accent_rgba, width=6)

    if kind == "cup":
        draw.rounded_rectangle((cx - r // 2, cy - r // 5, cx + r // 2, cy + int(r * 0.65)), radius=26, fill=fg_rgba)
        draw.arc((cx + r // 3, cy - r // 10, cx + int(r * 0.95), cy + r // 2), start=270, end=90, fill=accent_rgba, width=12)
        for dx in (-36, 0, 36):
            draw.line((cx + dx, cy - r // 3, cx + dx + 10, cy - int(r * 0.75)), fill=accent_rgba, width=8)
    elif kind == "chart":
        bars = [(-75, 45), (-15, 5), (45, -55)]
        for bx, top_off in bars:
            draw.rounded_rectangle((cx + bx, cy + top_off, cx + bx + 38, cy + 80), radius=10, fill=fg_rgba)
        draw.line((cx - 70, cy + 25, cx + 65, cy - 75), fill=accent_rgba, width=12)
    elif kind == "nodes":
        pts = [(cx - 70, cy - 45), (cx + 70, cy - 55), (cx, cy + 65), (cx + 10, cy - 5)]
        draw.line((pts[0], pts[3], pts[1], pts[2], pts[0]), fill=accent_rgba, width=8)
        for px, py in pts:
            draw.ellipse((px - 22, py - 22, px + 22, py + 22), fill=fg_rgba, outline=accent_rgba, width=5)
    elif kind == "pulse":
        pts = [
            (cx - 95, cy + 10),
            (cx - 45, cy + 10),
            (cx - 20, cy - 70),
            (cx + 15, cy + 75),
            (cx + 45, cy - 25),
            (cx + 95, cy + 10),
        ]
        draw.line(pts, fill=accent_rgba, width=14)
    else:
        draw.polygon(
            [
                (cx, cy - 90),
                (cx + 28, cy - 28),
                (cx + 94, cy - 20),
                (cx + 44, cy + 26),
                (cx + 58, cy + 92),
                (cx, cy + 58),
                (cx - 58, cy + 92),
                (cx - 44, cy + 26),
                (cx - 94, cy - 20),
                (cx - 28, cy - 28),
            ],
            fill=accent_rgba,
            outline=fg_rgba,
        )


def render_vector_slide(w: int, h: int, theme_pack: dict, idx: int, tag: str, heading: str, body: str, dest: Path):
    top, bottom, accent = theme_pack["palette"][idx % len(theme_pack["palette"])]
    base = Image.new("RGBA", (w, h), top + (255,))
    draw = ImageDraw.Draw(base, "RGBA")

    for y in range(h):
        t = y / max(1, h - 1)
        col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
        draw.line([(0, y), (w, y)], fill=col)

    grid_step = 96
    for x in range(0, w, grid_step):
        draw.line([(x, 0), (x, h)], fill=(255, 255, 255, 16), width=1)
    for y in range(0, h, grid_step):
        draw.line([(0, y), (w, y)], fill=(255, 255, 255, 16), width=1)

    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow, "RGBA")
    seed_byte = int(hashlib.md5(f"{title}-{idx}".encode()).hexdigest()[:2], 16)
    gx = int(w * (0.25 + 0.5 * (seed_byte / 255.0)))
    gy = int(h * (0.58 if is_vertical else 0.5))
    gdraw.ellipse((gx - 340, gy - 340, gx + 340, gy + 340), fill=accent + (68,))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    base = Image.alpha_composite(base, glow)

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay, "RGBA")

    pad_x = int(w * 0.08)
    top_y = int(h * (0.11 if is_vertical else 0.13))

    font_tag = load_font(int(min(w, h) * 0.03), bold=True)
    font_title = load_font(int(min(w, h) * 0.052), bold=True)
    font_head = load_font(int(min(w, h) * 0.038), bold=True)
    font_body = load_font(int(min(w, h) * 0.033), bold=False)

    odraw.rounded_rectangle((pad_x, top_y, pad_x + 320, top_y + 58), radius=29, fill=accent + (255,))
    odraw.text((pad_x + 24, top_y + 13), tag, fill=(15, 23, 42, 255), font=font_tag)

    title_wrapped = textwrap.fill(title, width=18 if is_vertical else 30)
    y_title = top_y + 92
    odraw.multiline_text((pad_x, y_title), title_wrapped, fill=(248, 250, 252, 255), font=font_title, spacing=12)
    bbox = odraw.multiline_textbbox((pad_x, y_title), title_wrapped, font=font_title, spacing=12)

    icon_cy = int(bbox[3] + (h * 0.20 if is_vertical else h * 0.22))
    draw_vector_icon(odraw, theme_pack["icon"], w // 2, icon_cy, int(min(w, h) * 0.22), accent, (248, 250, 252))

    card_top = icon_cy + int(min(w, h) * 0.18)
    card_bottom = min(h - (360 if is_vertical else 180), card_top + (270 if is_vertical else 210))
    odraw.rounded_rectangle(
        (pad_x, card_top, w - pad_x, card_bottom),
        radius=28,
        fill=(15, 23, 42, 185),
        outline=accent + (210,),
        width=3,
    )
    odraw.text((pad_x + 32, card_top + 26), heading, fill=accent + (255,), font=font_head)
    body_wrapped = textwrap.fill(body, width=28 if is_vertical else 48)
    odraw.multiline_text((pad_x + 32, card_top + 82), body_wrapped, fill=(241, 245, 249, 255), font=font_body, spacing=10)

    final_img = Image.alpha_composite(base, overlay)
    final_img.convert("RGB").save(dest)


def build_animated_clip(img_path: Path, out_clip: Path, duration_sec: float, zoom_dir: int, fps: int = 24) -> None:
    frames = max(24, int(round(duration_sec * fps)))
    z_expr = f"1+0.08*on/{frames}" if zoom_dir > 0 else f"1.08-0.08*on/{frames}"

    vf = (
        f"zoompan=z='{z_expr}':"
        f"x='(iw-iw/zoom)*0.5+(iw*0.02)*sin(on/30)':"
        f"y='(ih-ih/zoom)*0.45+(ih*0.015)*cos(on/38)':"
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
    run_cmd(cmd, f"build_animated_clip({out_clip.name})")


scenes = build_scenes(title, target_duration)
full_narration = " ".join(narr for _, _, narr in scenes)
theme_pack = TOPIC_THEMES[detect_topic_key(title)]

audio_path = OUT_DIR / "voice.mp3"
srt_path = OUT_DIR / "subtitles.srt"
merged_video = OUT_DIR / "merged_slides.mp4"
final_path = OUT_DIR / "final.mp4"


async def make_audio():
    comm = edge_tts.Communicate(full_narration, voice)
    await comm.save(str(audio_path))


asyncio.run(make_audio())

probe = run_cmd(
    [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ],
    "ffprobe_audio",
)
audio_dur = max(1.0, float(probe.stdout.strip() or target_duration))
final_dur = max(float(target_duration), audio_dur)

write_srt(scenes, audio_dur, srt_path)

fade_dur = 0.6
num_scenes = len(scenes)
total_overlap = fade_dur * (num_scenes - 1)
clip_dur = max(4.0, (final_dur + total_overlap) / num_scenes)

scale_w, scale_h = int(width * 1.18), int(height * 1.18)
clip_paths: list[Path] = []

for idx, (tag, heading, narr) in enumerate(scenes):
    img_p = OUT_DIR / f"slide_{idx + 1}.png"
    clip_p = OUT_DIR / f"clip_{idx + 1}.mp4"
    render_vector_slide(scale_w, scale_h, theme_pack, idx, tag, heading, narr, img_p)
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
        "-i", str(clip_paths[0]),
        "-i", str(clip_paths[1]),
        "-i", str(clip_paths[2]),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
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

bar_h = 8
vf_final = (
    f"drawbox=x=0:y=ih-{bar_h}:w='iw*min(t/{final_dur:.2f},1)':h={bar_h}:color=0x38bdf8@0.95:t=fill,"
    f"subtitles='{srt_escaped}':force_style='{sub_style}',format=yuv420p"
)

run_cmd(
    [
        "ffmpeg", "-y",
        "-i", str(merged_video),
        "-i", str(audio_path),
        "-vf", vf_final,
        "-map", "0:v:0", "-map", "1:a:0",
        "-t", f"{final_dur:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        str(final_path),
    ],
    "final_render",
)
