"""Built-in avatar marks.

Twelve drawn shapes and ten accent colours, rendered as inline SVG. Inline
rather than a CSS class because Tailwind utilities that are not in the committed
app.css build render as nothing - the trap that made the first save button
invisible.

The colours are the same ten the community report initials already use, so
nothing new needs compiling.
"""
from __future__ import annotations

from typing import Final
from markupsafe import Markup

# (name, svg inner content) on a 24x24 viewBox.
MARKS: Final[tuple[tuple[str, str], ...]] = (
    ("circle", '<circle cx="12" cy="12" r="7"/>'),
    ("ring", '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.5"/>'),
    ("triangle", '<path d="M12 5 L19.5 18 L4.5 18 Z"/>'),
    ("square", '<rect x="5.5" y="5.5" width="13" height="13" rx="2"/>'),
    ("diamond", '<path d="M12 4 L20 12 L12 20 L4 12 Z"/>'),
    ("hexagon", '<path d="M12 3.5 L19.4 7.75 L19.4 16.25 L12 20.5 L4.6 16.25 L4.6 7.75 Z"/>'),
    ("star", '<path d="M12 4 L14.3 9.6 L20.3 10.1 L15.7 14.1 L17.1 20 L12 16.8 L6.9 20 L8.3 14.1 L3.7 10.1 L9.7 9.6 Z"/>'),
    ("chevron", '<path d="M5 15 L12 8 L19 15"/>'),
    ("orbit", '<circle cx="12" cy="12" r="3.2"/><ellipse cx="12" cy="12" rx="8.2" ry="3.6" transform="rotate(-28 12 12)"/>'),
    ("cross", '<path d="M12 4.5 L12 19.5 M4.5 12 L19.5 12"/>'),
    ("wave", '<path d="M4 14.5 Q8 9 12 13 T20 11.5"/>'),
    ("key", '<circle cx="8.5" cy="12" r="3.6"/><path d="M12.1 12 H20 M17 12 V15.2"/>'),
)

COLOURS: Final[tuple[tuple[str, str], ...]] = (
    ("purple", "#a78bfa"),
    ("indigo", "#818cf8"),
    ("cyan", "#22d3ee"),
    ("blue", "#60a5fa"),
    ("teal", "#2dd4bf"),
    ("pink", "#f472b6"),
    ("sky", "#38bdf8"),
    ("orange", "#fb923c"),
    ("rose", "#fb7185"),
    ("emerald", "#34d399"),
)

MARK_COUNT: Final[int] = len(MARKS)
COLOUR_COUNT: Final[int] = len(COLOURS)


def _clean(value: object, limit: int) -> int | None:
    """Only accept an int inside range. Anything else means "not chosen"."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if 0 <= value < limit:
        return value
    return None


def avatar_inner(mark: object, colour: object, initial: str = "?") -> Markup:
    """Render the inside of an avatar circle.

    A chosen mark wins. With no valid choice this returns the initial, which is
    what every account shows today - so nothing changes for anyone who has not
    picked one.
    """
    chosen_mark = _clean(mark, MARK_COUNT)
    if chosen_mark is None:
        return Markup(
            '<span class="radar-avatar-initial">{}</span>'.format(
                Markup.escape((initial or "?")[:1].upper() or "?")
            )
        )
    chosen_colour = _clean(colour, COLOUR_COUNT) or 0
    stroke = COLOURS[chosen_colour][1]
    shape = MARKS[chosen_mark][1]
    return Markup(
        '<svg viewBox="0 0 24 24" width="100%" height="100%" fill="none" '
        'stroke="{stroke}" stroke-width="1.7" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true" focusable="false">{shape}</svg>'.format(
            stroke=stroke, shape=Markup(shape)
        )
    )
