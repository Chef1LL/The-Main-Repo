"""Turning timed words into captions: an SRT file and styled on-screen text."""

STYLES = {
    # words per caption, characters per line, font size and distance from the bottom as a share of height
    "clean": {"words": 14, "chars": 40, "size": 0.05, "margin": 0.07, "upper": False, "highlight": False},
    "bold": {"words": 3, "chars": 18, "size": 0.085, "margin": 0.2, "upper": True, "highlight": False},
    "highlight": {"words": 4, "chars": 22, "size": 0.075, "margin": 0.2, "upper": True, "highlight": True},
}


def group_words(words: list[dict], max_words: int = 14, max_chars: int = 80,
                max_seconds: float = 5, gap: float = 0.7) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for word in words:
        current = groups[-1] if groups else None
        if (not current or len(current) >= max_words
                or len(" ".join(w["text"] for w in [*current, word])) > max_chars
                or word["end"] - current[0]["start"] > max_seconds
                or word["start"] - current[-1]["end"] > gap
                or current[-1]["text"][-1] in ".?!"):
            groups.append([word])
        else:
            current.append(word)
    return groups


def _times(groups: list[list[dict]]) -> list[tuple[float, float]]:
    """Hold each caption slightly after its last word, without touching the next."""
    times = []
    for i, group in enumerate(groups):
        end = max(group[-1]["end"] + 0.25, group[0]["start"] + 0.6)
        if i + 1 < len(groups):
            end = min(end, groups[i + 1][0]["start"])
        times.append((group[0]["start"], max(end, group[0]["start"] + 0.05)))
    return times


def _split_lines(texts: list[str], limit: int) -> int:
    """Index where a second line starts, balancing the two; 0 for one line."""
    if len(" ".join(texts)) <= limit or len(texts) < 2:
        return 0
    return min(range(1, len(texts)),
               key=lambda i: abs(len(" ".join(texts[:i])) - len(" ".join(texts[i:]))))


def _stamp(seconds: float, unit: int, separator: str) -> str:
    total = round(seconds * unit)
    whole, part = divmod(total, unit)
    hours = f"{whole // 3600:02d}" if unit == 1000 else str(whole // 3600)
    return f"{hours}:{whole // 60 % 60:02d}:{whole % 60:02d}{separator}{part:0{len(str(unit)) - 1}d}"


def to_srt(words: list[dict]) -> str:
    style = STYLES["clean"]
    groups = group_words(words, style["words"], style["chars"] * 2)
    blocks = []
    for number, (group, (start, end)) in enumerate(zip(groups, _times(groups)), 1):
        texts = [w["text"] for w in group]
        split = _split_lines(texts, style["chars"])
        text = "\n".join([" ".join(texts[:split]), " ".join(texts[split:])]) if split else " ".join(texts)
        blocks.append(f"{number}\n{_stamp(start, 1000, ',')} --> {_stamp(end, 1000, ',')}\n{text}\n")
    return "\n".join(blocks)


def to_ass(words: list[dict], width: int, height: int, style: str = "clean",
           font: str = "Arial", accent: str = "FFD400") -> str:
    look = STYLES[style]
    portrait = height > width
    base = width if portrait else height
    size = round(base * look["size"] * (1.15 if portrait else 1))
    chars = min(look["chars"], int(width * 0.86 / (size * 0.52)))
    rgb = accent.lstrip("#")
    accent_tag = f"{{\\c&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&}}"
    out = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Main,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(2, round(size * 0.07))},{round(size * 0.03)},2,{round(width * 0.05)},{round(width * 0.05)},"
        f"{round(height * look['margin'])},1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    def line(start, end, texts, active=None):
        split = _split_lines(texts, chars)
        shown = [f"{accent_tag}{t}{{\\c}}" if i == active else t for i, t in enumerate(texts)]
        text = " ".join(shown[:split]) + "\\N" + " ".join(shown[split:]) if split else " ".join(shown)
        out.append(f"Dialogue: 0,{_stamp(start, 100, '.')},{_stamp(end, 100, '.')},Main,,0,0,0,,{text}")

    groups = group_words(words, look["words"], chars * 2)
    for group, (start, end) in zip(groups, _times(groups)):
        # Braces and backslashes are formatting codes in this file type, so they can't come from speech.
        texts = [w["text"].translate({ord("{"): "(", ord("}"): ")", ord("\\"): "/", ord("\n"): " "}) for w in group]
        if look["upper"]:
            texts = [t.upper() for t in texts]
        if not look["highlight"]:
            line(start, end, texts)
            continue
        for i, word in enumerate(group):
            line(start if i == 0 else word["start"], group[i + 1]["start"] if i + 1 < len(group) else end, texts, i)
    return "\n".join(out) + "\n"
