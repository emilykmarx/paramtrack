#!/usr/bin/env python3
"""Write one agent's brief from brief.md: keep the text shared by both variants and the chosen variant's blocks, then
fill in the {placeholders}.

Usage: fill_brief.py <full|baseline> <out file> name=value ...

brief.md marks where the two briefs differ with lines of their own:
    <<full>>
    ...text only the full (skill) brief has...
    <<baseline>>
    ...text only the baseline brief has...
    <<end>>
Either part may be empty. Every {placeholder} left in the chosen variant must be given (`name=value`; a value may be
empty, e.g. `source_notes=`); the script fails if one is missing or unused, so a typo can't slip through."""
import os, re, sys

variant, out = sys.argv[1], sys.argv[2]
assert variant in ("full", "baseline"), variant
values = dict(a.split("=", 1) for a in sys.argv[3:])
src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "brief.md")
keep, lines = True, []
for line in open(src).read().split("\n"):
    if line in ("<<full>>", "<<baseline>>"):
        keep = line == f"<<{variant}>>"
    elif line == "<<end>>":
        keep = True
    elif keep:
        lines.append(line)
text = "\n".join(lines)
needed = set(re.findall(r"\{([a-z_]+)\}", text))
if needed != set(values):
    sys.exit(f"placeholders missing: {sorted(needed - set(values))}; given but unused: {sorted(set(values) - needed)}")
for k, v in values.items():
    text = text.replace("{" + k + "}", v)
open(out, "w").write(text)
