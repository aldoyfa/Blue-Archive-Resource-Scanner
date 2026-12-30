"""Draw how the scanner identified an item, equipment or student screenshot.

The picture shows the game panel, the closest artwork with its real scores,
and which answer the picture alone gives compared to the scanner's:

    python -m tools.match_preview shot.png
    python -m tools.match_preview shot.png --kind student --top 5
    python -m tools.match_preview shot.png --output comparison.png
"""

import argparse
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from rapidfuzz import fuzz, process

from src.constant import Screen
from src.core.area import Region, Size
from src.core.image import crop_image
from src.core.paths import Path_Config
from src.locations.space import ScriptSpace
from src.utils.data.game_tables import equipment, items, students_by_id
from src.utils.matching import items as item_matching
from src.utils.matching import students as student_matching
from src.utils.matching.artwork import icon_artwork, student_artwork
from src.utils.matching.identifier import rank_artwork
from src.utils.matching.template import scales_around
from src.utils.ocr.extract import extract_from_region, extract_item_name
from src.utils.ocr.student_fields import NAME_FIELD

KINDS = ("item", "equipment", "student")

INK, GREY, LINE = "#1f2937", "#6b7280", "#d1d5db"
GREEN, RED = "#15803d", "#b91c1c"
GAP, ROW, COLUMN, PANEL_WIDTH = 20, 110, 520, 600


@dataclass(frozen=True)
class Preview:
    """Everything the picture shows."""

    panel: np.ndarray
    ocr_name: str
    closest: list[tuple[str, float, Path]]
    by_picture: str | None
    result: str | None


def _names(kind: str) -> dict:
    """Database names by icon, or by id for students."""
    if kind == "student":
        return {key: row.get("name") for key, row in students_by_id().items()}
    rows = equipment() if kind == "equipment" else items()
    return {row["icon"]: row.get("name") for row in rows if row.get("icon")}


def _read_name(image: np.ndarray, space: ScriptSpace, kind: str) -> str:
    if kind == "student":
        return extract_from_region(
            image, NAME_FIELD.region(space), space.transform, mode=NAME_FIELD.mode
        )
    grid = Screen.EQUIPMENT if kind == "equipment" else Screen.ITEMS
    return extract_item_name(image, space, grid)


def detect_kind(image: np.ndarray, space: ScriptSpace) -> str:
    """The kind whose database has the name closest to the one on screen."""

    def similarity(kind: str) -> float:
        name = _read_name(image, space, kind)
        found = process.extractOne(name, _names(kind).values(), scorer=fuzz.ratio)
        return found[1] if name and found else 0.0

    return max(KINDS, key=similarity)


def _crop_panel(
    image: np.ndarray, space: ScriptSpace, regions: list[Region], margin: Size
) -> np.ndarray:
    """The part of the screen holding ``regions``, without the currency bar.

    ``margin`` is the extra room on the left and at the top.
    """
    left = min(region.x for region in regions) - margin.width
    top = min(region.y for region in regions) - margin.height
    right = max(region.right for region in regions) + GAP
    bottom = max(region.bottom for region in regions) + GAP
    return crop_image(
        image, Region(left, top, right - left, bottom - top), space.transform
    )


def build_preview(
    image: np.ndarray, space: ScriptSpace, kind: str, top: int
) -> Preview:
    """Run the scanner's own matching on ``image`` and collect its answers."""
    names = _names(kind)
    ocr_name = _read_name(image, space, kind)

    if kind == "student":
        settings, base_scale = student_matching, student_matching.PORTRAIT_SCALE
        artwork_for = student_artwork
        search = space.locations.StudentSearchPattern
        picture = search.PORTRAIT
        regions = [picture, search.STUDENT_NAME, search.COMBAT_TYPES]
        margin = Size(50, 0)

        def identify(name: str | None):
            return student_matching.identify_student(image, space, name).student_id
    else:
        settings, base_scale = item_matching, item_matching.ICON_SCALE
        artwork_for = partial(icon_artwork, kind)
        search = getattr(space.locations.SearchPattern, kind.upper())
        picture = search.ICON
        regions = [picture, search.NAME, search.OWNED]
        margin = Size(GAP, 75)

        def identify(name: str | None):
            match = item_matching.identify_icon(image, space, kind, name)
            return match.icon if match else None

    # The same two passes as the scanner: a quick one over everything, then a
    # careful one over the shortlist.
    roi = crop_image(image, picture, space.transform)
    base = space.transform.scale * base_scale
    quick = rank_artwork(
        roi,
        names,
        artwork_for,
        scales_around(base, 0.0, settings.SCALE_STEP),
        shrink=getattr(settings, "_QUICK_PASS_SHRINK", 1),
    )
    ranked = rank_artwork(
        roi,
        [key for _, key, _ in quick[: settings._SHORTLIST_SIZE]],
        artwork_for,
        scales_around(base, settings.SCALE_SPAN, settings.SCALE_STEP),
    )
    return Preview(
        panel=_crop_panel(image, space, regions, margin),
        ocr_name=ocr_name,
        closest=[
            (names[key], score, artwork_for(key)) for score, key, _ in ranked[:top]
        ],
        by_picture=names.get(identify(None)),
        result=names.get(identify(ocr_name)),
    )


def draw_preview(preview: Preview) -> Image.Image:
    """Lay the preview out: the panel on the left, the answers on the right."""
    title, text = ImageFont.load_default(24), ImageFont.load_default(20)
    panel = Image.fromarray(cv2.cvtColor(preview.panel, cv2.COLOR_BGR2RGB))
    panel = panel.resize(
        (PANEL_WIDTH, round(PANEL_WIDTH * panel.height / panel.width)),
        Image.Resampling.LANCZOS,
    )

    left = PANEL_WIDTH + 2 * GAP
    answers_top = 60 + len(preview.closest) * (ROW + 10) + GAP
    height = max(60 + panel.height, answers_top + 40 + 3 * 60) + GAP
    page = Image.new("RGB", (left + COLUMN + GAP, height), "white")
    draw = ImageDraw.Draw(page)

    draw.text((GAP, 16), "On screen", INK, title)
    page.paste(panel, (GAP, 60))

    draw.text((left, 16), "Closest pictures", INK, title)
    for index, (name, score, path) in enumerate(preview.closest):
        y = 60 + index * (ROW + 10)
        draw.rounded_rectangle((left, y, left + COLUMN, y + ROW), 12, outline=LINE)
        artwork = Image.open(path).convert("RGBA")
        artwork.thumbnail((120, ROW - 16), Image.Resampling.LANCZOS)
        page.paste(
            artwork,
            (left + 75 - artwork.width // 2, y + (ROW - artwork.height) // 2),
            artwork,
        )
        draw.text((left + 150, y + 24), name, INK, title)
        draw.text((left + 150, y + 60), f"score {score:.3f}", GREY, text)

    picture_color = GREEN if preview.by_picture == preview.result else RED
    draw.text((left, answers_top), "Answers", INK, title)
    for index, (label, value, color) in enumerate(
        (
            ("Name read", preview.ocr_name, INK),
            ("Picture only", preview.by_picture, picture_color),
            ("Scanner", preview.result, GREEN),
        )
    ):
        y = answers_top + 40 + index * 60
        color = color if value else GREY
        value = value or "not sure"
        size = min(24, int(24 * (COLUMN - 170) / title.getlength(value)))
        draw.rounded_rectangle((left, y, left + COLUMN, y + 50), 12, outline=color)
        draw.text((left + 16, y + 14), label, GREY, text)
        draw.text(
            (left + 150, y + 25),
            value,
            color,
            ImageFont.load_default(size),
            anchor="lm",
        )
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("screenshot", type=Path, help="game screenshot to explain")
    parser.add_argument(
        "--kind", choices=KINDS, help="what it shows (default: detected from the name)"
    )
    parser.add_argument(
        "--top", type=int, default=2, help="closest pictures to show (default 2)"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="where to save it (default: output/match_<screenshot>.png)",
    )
    args = parser.parse_args()

    image = cv2.imread(str(args.screenshot))
    if image is None:
        raise SystemExit(f"Cannot read {args.screenshot}")
    height, width = image.shape[:2]
    space = ScriptSpace.for_screen(Size(width, height))

    kind = args.kind or detect_kind(image, space)
    preview = build_preview(image, space, kind, args.top)
    output = args.output or Path_Config.OUTPUT_DIR / f"match_{args.screenshot.stem}.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    draw_preview(preview).save(output)

    print(f"{kind}: read {preview.ocr_name!r}")
    for name, score, _ in preview.closest:
        print(f"  {score:.3f}  {name}")
    print(f"Picture only: {preview.by_picture}\nScanner: {preview.result}")
    print(f"Saved: {output}")


if __name__ == "__main__":
    main()
