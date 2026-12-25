"""Justified paragraph drawing of the text widgets (`FUN_0045e01d` line classifier, `FUN_0045da67` word spreader; docs/engine/ui-layout.md 11.4, CONFIRMED).

A wrapped line is *joined* when it is not the last line of its paragraph (the exe: the wrapper ends a paragraph's last line with a CR).  A joined line is spread over the
widget's width; the first line of a paragraph is indented by `widths[32]` of the font, the `.dat` width of `@` (`[[font+8]+0x80]`, `0x45e273`: font1 10, font2 6, font3 0,
font4 14 px), and is also spread when its measure with one more space is wider than the whole width.  The wrapper does not know the indent, so an indented first line may
pass the right edge.  Spreading: the words are cut at single spaces, the free width `width - sum(word widths)` is shared over the `n - 1` gaps as a *double*, each word is drawn at
the truncated running x.  One word is drawn at x.  Pure: `measure(str) -> int`."""


def spread(line, x, width, measure):
    """`FUN_0045da67`: [(word, x)] of one spread line starting at `x` with `width` pixels."""
    words = line.split()
    if not words:
        return []
    total = sum(measure(w) for w in words)
    gap = (width - total) / (len(words) - 1) if len(words) > 1 else float(width - total)
    out, fx = [], float(x)
    for w in words:
        out.append((w, int(fx)))
        fx += measure(w) + gap
    return out


INDENT_GLYPH = 32               # `@` (0x40): the width-table entry the exe uses as the first-line indent


def font_indent(font):
    """The first-line indent of `font` (`allods2.graphics.Font`; None = no install: 0)."""
    return font.width(INDENT_GLYPH) if font is not None else 0


def line_words(line, x, width, measure, first, joined, indent=0):
    """`FUN_0045e01d` for one line: [(text, x)] to draw.  `first` = first line of its paragraph, `joined` = not the last line of it."""
    line = line.rstrip(b"\r" if isinstance(line, bytes) else "\r")           # str or font bytes
    if first:
        if measure(line + (b" " if isinstance(line, bytes) else " ")) > width:            # `0x59dd88` appends a space before the measure
            joined = True
        x, width = x + indent, width - indent
    if not joined:
        return [(line, x)]
    return spread(line, x, width, measure)


def paragraph_flags(lines_per_paragraph):
    """[(first, joined)] for the lines of paragraphs given as lists of lines."""
    out = []
    for para in lines_per_paragraph:
        n = len(para)
        out += [(i == 0, i < n - 1) for i in range(n)]
    return out


def first_lines(joined):
    """[first] for a list of `joined` flags: line 0 and every line after a paragraph's last one."""
    return [i == 0 or not joined[i - 1] for i in range(len(joined))]
