"""Split Raspberry Pi's CM4 footprint into one footprint per DF40 header.

JLCPCB assembles by designator, and each designator maps to a single LCSC
part, so the two DF40C-100DS-0.4V(51) headers must be separate footprints.
Both outputs keep the original origin: placing J1 and J2 at the *same* X/Y
with the same rotation reproduces Raspberry Pi's exact connector spacing.

J1 (pins 1-100) also carries the CM4 outline silk and the four M2.5 holes.
"""

import re
import sys
from pathlib import Path

SPLIT_X = 18.0  # pads 1-100 sit at x ~ 0, pads 101-200 at x ~ 33


def top_level_forms(text):
    """Yield (start, end) of each top-level child s-expression of the module."""
    depth = 0
    start = None
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
            if depth == 2:
                start = i
        elif ch == ")":
            if depth == 2 and start is not None:
                yield start, i + 1
                start = None
            depth -= 1


def x_of(form):
    m = re.search(r"\((?:at|start) ([-\d.]+) ", form)
    return float(m.group(1)) if m else None


def classify(form):
    """Return 'A', 'B', 'both' or 'drop' for a top-level form."""
    head = form[1:].split(None, 1)[0]
    if head == "pad":
        num = re.match(r'\(pad "([^"]*)"', form).group(1)
        if num == "":
            return "A"
        return "A" if int(num) <= 100 else "B"
    if head in ("descr", "tags", "attr", "layer", "tedit"):
        return "both"
    if head == "fp_text":
        return "both"
    if head == "model":
        return "drop"
    if head in ("fp_line", "fp_arc", "fp_circle", "fp_rect", "fp_poly"):
        if "F.CrtYd" in form or "F.Fab" in form:
            x = x_of(form)
            return "A" if x is None or x < SPLIT_X else "B"
        return "A"
    return "both"


def split(src_text, name_a, name_b):
    m = re.match(r'\((module|footprint) "?([^"\s]+)"?', src_text)
    if not m:
        raise ValueError("not a KiCad footprint")
    forms = list(top_level_forms(src_text))
    header_end = forms[0][0]
    header = src_text[:header_end]
    out = {}
    for which, name in (("A", name_a), ("B", name_b)):
        body = []
        for s, e in forms:
            f = src_text[s:e]
            c = classify(f)
            if c == "both" or c == which:
                if f.startswith("(fp_text value"):
                    f = re.sub(r'value "[^"]*"', f'value "{name}"', f)
                body.append("  " + f)
        new_header = re.sub(r'\((module|footprint) "?[^"\s]+"?', f'(\\1 "{name}"', header, count=1)
        out[name] = new_header.rstrip() + "\n" + "\n".join(body) + "\n)\n"
    return out


def main(src, dest_dir):
    text = Path(src).read_text()
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    for name, body in split(text, "CM4_DF40_J1_pins1-100", "CM4_DF40_J2_pins101-200").items():
        (dest / f"{name}.kicad_mod").write_text(body)
        print("wrote", dest / f"{name}.kicad_mod")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
