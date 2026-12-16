"""osprobe — an AI-assisted security testing harness for operating systems you own.

osprobe helps you test your own OS hands-on: fuzzing a custom kernel booted in
QEMU, probing a network-facing service, or reviewing a source tree. Every run,
event, and finding is written to a persistent SQLite store so nothing is lost
between sessions, and an optional LLM-in-the-loop triages crashes and proposes
the next thing to try.

This tool is intended only for systems you own or are explicitly authorized to
test.
"""

__version__ = "0.1.0"
