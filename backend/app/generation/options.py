"""Public bounded output presets; long edge determines the resolution label."""

RATIOS = ("1:1", "16:9", "9:16", "4:3", "3:4")
RESOLUTIONS = {"1K": 1024, "2K": 2048, "4K": 4096}


def dimensions(aspect_ratio="1:1", resolution="4K"):
    if aspect_ratio not in RATIOS or resolution not in RESOLUTIONS:
        raise ValueError("Unsupported image settings")
    x, y = map(int, aspect_ratio.split(":"))
    edge = RESOLUTIONS[resolution]
    return edge * x // max(x, y), edge * y // max(x, y)
