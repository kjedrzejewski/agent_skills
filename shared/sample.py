"""sample.py -- makes short clips with known content, for trying the tools out on this computer.

  make_scene(folder)            a 20-second scene: two people talk, subtitles and a sign are in the picture
  make_hard_lines(file)         7 seconds with subtitles that are easily overlooked
  make_slide(file)              a still slide on which one line after another appears
  make_counter(file, number)    a clip in which every frame carries its own number as a pattern of bars
  read_counter(picture)         -> (number of the clip, number of the frame)
  voices("en"), speak(…)        speech of the system, if there is any

Nothing is downloaded. On macOS the two people speak with voices of the system; elsewhere every line is
a tone of the right length, and only the steps that need real speech are skipped.
"""
from __future__ import annotations

import functools
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from .media import audio, has_encoder, tool

RATE = 48000
FPS = 25
LINES = [                                                   # (speaker, line)
    ("Nora", "Good evening. Is this the lighthouse?"),
    ("Tom", "It was, once. Come in, it is raining."),
    ("Nora", "I am looking for Captain Morris."),
    ("Tom", "He left at half past nine."),
    ("Nora", "Did he leave a letter?"),
    ("Tom", "No letter. Only this key."),
]
SPEAKERS = {"Nora": ("Samantha", "Kathy", "Karen", "Moira"), "Tom": ("Daniel", "Alex", "Aaron", "Rishi")}
SIGN = "HARBOUR OFFICE"
SIGN_TIME = (2.0, 6.0)
HARD_LINES = [                                              # (start, end, text, colour)
    (0.6, 1.4, "Wait!", (255, 255, 255)),
    (1.72, 2.52, "Wait!", (255, 255, 255)),                 # the same word again after a short gap
    (3.0, 4.4, "Nobody heard the bell.", (110, 110, 110)),  # hardly brighter than the picture behind it
    (4.8, 6.4, "The door was open.", (255, 255, 255)),      # over a cut from a dark to a bright picture
]
HARD_CUT = 5.2                                              # [s] when that cut comes
SLIDE = [(0.0, "The old lighthouse"), (2.0, "built in 1843"), (4.0, "closed in 1971")]      # (appears at, line)
COUNTER_BITS = 20                                           # 4 bits for the clip, 16 for the frame


# ---------------------------------------------------------------- sound

@functools.lru_cache
def voices(language: str) -> list[str]:
    """Voices of macOS that speak a language ("en", "fr"), the more natural ones first; empty elsewhere,
    because no other system has a program that writes speech to a file."""
    if not shutil.which("say"):
        return []
    listing = subprocess.run(["say", "-v", "?"], capture_output=True).stdout.decode("utf-8", "replace")
    found = re.findall(rf"^(.+?)\s+{language}[_-]\w+\s+#", listing, re.M)
    return sorted(found, key=lambda name: "(" in name)      # "Eddy (French (France))" is a simpler voice


def speak(text: str, voice: str) -> "object":
    """Samples of a text spoken by a voice of the system, without silence at the ends."""
    import numpy as np
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "speech.wav"
        subprocess.run(["say", "-v", voice, "-o", str(output), "--file-format=WAVE",
                        "--data-format=LEI16@48000", text], check=True, capture_output=True)
        samples = audio(output, rate=RATE)
    loud = np.flatnonzero(np.abs(samples) > 0.005)
    return samples[loud[0]:loud[-1] + 1] * 0.7


def tone(seconds: float, pitch: float) -> "object":
    """A sound that stands for speech where there is no voice."""
    import numpy as np
    return 0.2 * np.sin(2 * np.pi * pitch * np.arange(int(seconds * RATE)) / RATE).astype(np.float32)


def _line_of(speaker: str, text: str) -> "object":
    """One spoken line of the scene."""
    english = voices("en")
    if not english:
        return tone(len(text) / 15, pitch=330 if speaker == "Nora" else 220)
    return speak(text, next((name for name in SPEAKERS[speaker] if name in english), english[0]))


def write_wav(path: Path, samples: "object", rate: int = RATE) -> Path:
    import numpy as np
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return path


# ---------------------------------------------------------------- picture

def _background(width: int, height: int, time: float, seed: int = 0) -> "object":
    """A slowly moving pattern of colours, so that text recognition does not have it too easy."""
    import numpy as np
    from PIL import Image
    y, x = np.mgrid[0:height // 8, 0:width // 8]
    waves = [110 + 50 * np.sin(x / 9 + time * 0.6 + seed + colour) + 40 * np.cos(y / 7 - time * 0.4 + 2 * colour)
             for colour in range(3)]
    small = np.clip(np.stack(waves, -1), 0, 255).astype(np.uint8)
    return Image.fromarray(small).resize((width, height), Image.BILINEAR)


def _write_video(path: Path, size: tuple[int, int], pictures: "object", sound: Path) -> None:
    codec = ["libx264", "-preset", "fast", "-crf", "20"] if has_encoder("libx264") else ["mpeg4", "-q:v", "3"]
    command = [tool("ffmpeg"), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{size[0]}x{size[1]}", "-r", str(FPS), "-i", "-", "-i", str(sound), "-c:v", *codec,
               "-g", str(FPS * 4), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(path)]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    for picture in pictures:
        process.stdin.write(picture.tobytes())
    process.stdin.close()
    if process.wait():
        raise RuntimeError(f"ffmpeg could not write {path}")


# ---------------------------------------------------------------- the two clips

def make_scene(folder: str | Path, burn_in: bool = True, only_spoken: tuple[int, ...] = ()) -> dict:
    """Write scene.mp4 and return what is in it: the lines with their times, and the sign.

    burn_in      draw English subtitles into the picture
    only_spoken  numbers of lines (from 0) that are heard but get no subtitle"""
    import numpy as np
    from PIL import ImageDraw, ImageFont
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    width, height = 960, 540
    time, pieces, lines = 1.0, [], []
    for speaker, text in LINES:
        samples = _line_of(speaker, text)
        seconds = len(samples) / RATE
        lines.append({"start": round(time * FPS) / FPS, "end": round((time + seconds) * FPS) / FPS,
                      "speaker": speaker, "text": text, "subtitle": burn_in and len(lines) not in only_spoken})
        pieces.append((time, samples))
        time += seconds + 0.6
    total = max(time + 1.0, SIGN_TIME[1] + 1)
    sound = 0.01 * np.sin(2 * np.pi * 110 * np.arange(int(total * RATE)) / RATE)
    for start, samples in pieces:
        position = int(start * RATE)
        sound[position:position + len(samples)] += samples
    subtitle_font, sign_font = ImageFont.load_default(30), ImageFont.load_default(28)

    def pictures():
        for number in range(int(total * FPS)):
            now = number / FPS
            picture = _background(width, height, now)
            draw = ImageDraw.Draw(picture)
            if SIGN_TIME[0] <= now < SIGN_TIME[1]:
                draw.rectangle([60, 60, 340, 120], fill=(20, 60, 100))
                draw.text((200, 90), SIGN, font=sign_font, fill="white", anchor="mm")
            for line in lines:
                if line["subtitle"] and line["start"] - 1e-6 <= now < line["end"] - 1e-6:
                    draw.text((width / 2, height - 45), line["text"], font=subtitle_font, fill="white",
                              anchor="mm", stroke_width=2, stroke_fill="black")
            yield picture

    with tempfile.TemporaryDirectory() as temporary:
        track = write_wav(Path(temporary) / "sound.wav", sound)
        _write_video(folder / "scene.mp4", (width, height), pictures(), track)
    return {"lines": lines, "sign": {"text": SIGN, "start": SIGN_TIME[0], "end": SIGN_TIME[1]}}


def make_hard_lines(path: str | Path) -> Path:
    """Write a silent clip with HARD_LINES in the picture."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    width, height, font = 960, 540, ImageFont.load_default(30)

    def pictures():
        for number in range(int(7 * FPS)):
            now = number / FPS
            pixels = np.asarray(_background(width, height, now), np.float32)
            pixels = 150 + pixels * 0.4 if now >= HARD_CUT - 1e-6 else 40 + pixels * 0.25
            picture = Image.fromarray(pixels.astype(np.uint8))
            for start, end, text, colour in HARD_LINES:
                if start - 1e-6 <= now < end - 1e-6:
                    outline = 2 if min(colour) == 255 else 0
                    ImageDraw.Draw(picture).text((width / 2, height - 45), text, font=font, fill=colour, anchor="mm",
                                                 stroke_width=outline, stroke_fill="black")
            yield picture

    with tempfile.TemporaryDirectory() as temporary:
        track = write_wav(Path(temporary) / "sound.wav", np.zeros(7 * RATE))
        _write_video(Path(path), (width, height), pictures(), track)
    return Path(path)


def make_slide(path: str | Path) -> Path:
    """Write a silent clip with SLIDE: nothing in it moves, there is only more and more text."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    width, height, font = 1280, 720, ImageFont.load_default(34)

    def pictures():
        for number in range(int(6 * FPS)):
            picture = Image.new("RGB", (width, height), (24, 40, 66))
            for row, (start, text) in enumerate(SLIDE):
                if number / FPS >= start - 1e-6:
                    ImageDraw.Draw(picture).text((120, 140 + 130 * row), text, font=font, fill="white")
            yield picture

    with tempfile.TemporaryDirectory() as temporary:
        track = write_wav(Path(temporary) / "sound.wav", np.zeros(6 * RATE))
        _write_video(Path(path), (width, height), pictures(), track)
    return Path(path)


def make_counter(path: str | Path, number: int, seconds: float = 12.0) -> Path:
    """Write a clip whose every frame shows its number, with a sound that never repeats itself."""
    import numpy as np
    from PIL import ImageDraw, ImageFont
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = 640, 360
    font = ImageFont.load_default(60)
    random = np.random.default_rng(number)
    loudness = np.repeat(random.uniform(0.1, 1, int(seconds * 10) + 1), RATE // 10)[:int(seconds * RATE)]
    noise = np.convolve(random.normal(0, 1, len(loudness)), np.ones(12) / 12, "same")

    def pictures():
        for frame in range(int(seconds * FPS)):
            picture = _background(width, height, frame / FPS, seed=number * 2)
            draw = ImageDraw.Draw(picture)
            code = f"{number:04b}{frame:016b}"
            bar = width / COUNTER_BITS
            for i, bit in enumerate(code):
                colour = "white" if bit == "1" else "black"
                draw.rectangle([i * bar, 0, (i + 1) * bar - 1, height * 0.1], fill=colour)
            draw.text((width / 2, height / 2), str(frame), font=font, fill="white", anchor="mm",
                      stroke_width=3, stroke_fill="black")
            yield picture

    with tempfile.TemporaryDirectory() as temporary:
        track = write_wav(Path(temporary) / "sound.wav", noise * loudness * 0.3)
        _write_video(path, (width, height), pictures(), track)
    return path


def read_counter(picture: "object") -> tuple[int, int]:
    """Number of the clip and of the frame, read from the bars at the top of an RGB picture."""
    height, width = picture.shape[:2]
    row = picture[int(height * 0.03):int(height * 0.07)].reshape(-1, width, 3).mean((0, 2))
    bar = width / COUNTER_BITS
    middles = [row[int((i + 0.3) * bar):int((i + 0.7) * bar)].mean() for i in range(COUNTER_BITS)]
    bits = "".join("1" if brightness > 128 else "0" for brightness in middles)
    return int(bits[:4], 2), int(bits[4:], 2)
