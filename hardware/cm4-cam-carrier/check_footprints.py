"""Check every netlist pin lands on a real pad of its footprint.

Standard-library footprints are fetched from the KiCad release this board
targets; the two CM4 footprints are read from lib/CM4Carrier.pretty (run
fetch_cm4_footprint.sh first).
"""

import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
KICAD_REF = "10.0.8"
RAW = "https://gitlab.com/kicad/libraries/kicad-footprints/-/raw/{ref}/{lib}.pretty/{name}.kicad_mod"
LOCAL_LIBS = {"CM4Carrier": HERE / "lib" / "CM4Carrier.pretty"}


def sexp(text):
    tokens = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack = [[]]
    for tok in tokens:
        if tok == "(":
            stack.append([])
        elif tok == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(tok[1:-1] if tok.startswith('"') else tok)
    return stack[0][0]


def children(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def value(node, key, default=""):
    found = children(node, key)
    return found[0][1] if found and len(found[0]) > 1 else default


def parse_netlist(path):
    root = sexp(Path(path).read_text())
    comps, pins = {}, {}
    for comp in children(children(root, "components")[0], "comp"):
        ref = value(comp, "ref")
        comps[ref] = value(comp, "footprint")
        pins[ref] = set()
    for net in children(children(root, "nets")[0], "net"):
        for node in children(net, "node"):
            pins[value(node, "ref")].add(value(node, "pin"))
    return comps, pins


def footprint_pads(fp):
    lib, name = fp.split(":", 1)
    if lib in LOCAL_LIBS:
        text = (LOCAL_LIBS[lib] / f"{name}.kicad_mod").read_text()
    else:
        url = RAW.format(ref=KICAD_REF, lib=lib, name=urllib.parse.quote(name))
        text = urllib.request.urlopen(url, timeout=30).read().decode()
    if not text.lstrip().startswith(("(footprint", "(module")):
        raise FileNotFoundError(fp)
    return {p for p in re.findall(r'\(pad "([^"]*)"', text) if p}


def main(netlist):
    comps, pins = parse_netlist(netlist)
    cache, problems = {}, []
    for ref, fp in sorted(comps.items()):
        if not fp:
            problems.append(f"{ref}: no footprint")
            continue
        if fp not in cache:
            try:
                cache[fp] = footprint_pads(fp)
            except Exception as e:  # noqa: BLE001
                problems.append(f"{ref}: cannot load {fp}: {e}")
                continue
        pads = cache[fp]
        missing = pins[ref] - pads
        unused = pads - pins[ref]
        status = "OK" if not missing else "MISSING " + ",".join(sorted(missing))
        print(f"{ref:4} {fp:75} pins={len(pins[ref]):3} pads={len(pads):3} {status}"
              + (f"  (unconnected pads: {','.join(sorted(unused))})" if unused else ""))
        if missing:
            problems.append(f"{ref}: netlist pins {sorted(missing)} not on {fp}")
    for p in problems:
        print("ERROR:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else HERE / "out" / "cm4-cam-carrier.net"))
