#!/usr/bin/env python3
"""Fail on invisible or bidirectional Unicode in tracked text files (socle rule 3).

Flags zero-width characters, bidi controls (Trojan Source), line separators, Unicode tag
characters and variation-selector supplements, in file contents and in file names. ZWJ (U+200D)
and VS16 (U+FE0F) are tolerated in .md/.txt files only, for emoji. A BOM at offset 0 is allowed.

Known limit: homoglyphs (visible look-alike letters) are not detected.
"""

import argparse
import os
import subprocess
import sys

SUSPECT = set(range(0x200B, 0x2010))  # zero-width space .. RLM
SUSPECT |= set(range(0x202A, 0x202F))  # bidi embeddings / overrides
SUSPECT |= set(range(0x2060, 0x2065))  # word joiner, invisible operators
SUSPECT |= set(range(0x2066, 0x206A))  # bidi isolates
SUSPECT |= set(range(0x206A, 0x2070))  # deprecated format controls
SUSPECT |= set(range(0xFFF9, 0xFFFC))  # interlinear annotation controls
SUSPECT |= {0x2028, 0x2029, 0x2065, 0xFFFC}  # separators, reserved, object replacement
SUSPECT |= set(range(0xFE00, 0xFE10))  # variation selectors VS1-VS16 (text smuggling)
SUSPECT |= set(range(0x180B, 0x180E))  # Mongolian free variation selectors
SUSPECT |= set(range(0x1D173, 0x1D17B))  # musical format controls
SUSPECT |= {
    0x00AD,
    0x034F,
    0x061C,
    0x115F,
    0x1160,
    0x17B4,
    0x17B5,
    0x180E,
    0x2800,
    0x3164,
    0xFEFF,
    0xFE0E,
    0xFE0F,
    0xFFA0,
}
SUSPECT |= set(range(0xE0000, 0xE0080))  # tag characters
SUSPECT |= set(range(0xE0100, 0xE01F0))  # variation selectors supplement
TEXT_TOLERATED = {0x200D, 0xFE0F}
BINARY_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".bmp",
    ".pdf",
    ".zip",
    ".gz",
    ".tgz",
    ".tar",
    ".bz2",
    ".xz",
    ".7z",
    ".jar",
    ".class",
    ".pyc",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".so",
    ".dll",
    ".dylib",
    ".exe",
    ".bin",
    ".wasm",
    ".mp3",
    ".mp4",
    ".mov",
    ".sqlite",
)
TEXT_SUFFIXES = (".md", ".txt")


def scan_text(text, path):
    """Return [(line, col, codepoint)] of suspect characters."""
    tolerated = TEXT_TOLERATED if path.endswith(TEXT_SUFFIXES) else set()
    findings = []
    for line_no, line in enumerate(text.split("\n"), 1):
        for col, char in enumerate(line, 1):
            cp = ord(char)
            if cp not in SUSPECT or cp in tolerated:
                continue
            if cp == 0xFEFF and line_no == 1 and col == 1:
                continue
            findings.append((line_no, col, cp))
    return findings


def scan_file(path):
    """Return findings for one file.

    Bytes that are not valid UTF-8 are decoded with replacement, and a NUL byte does not make
    a file "binary": neither can exempt the rest of the file. Files with a UTF-16 BOM are
    decoded as UTF-16. Only a fixed list of binary extensions is skipped. An unreadable file
    raises OSError: the caller reports it as an error, never as clean.
    Limit: UTF-16 without a BOM is not decoded.
    """
    if path.lower().endswith(BINARY_SUFFIXES):
        return []
    with open(path, "rb") as handle:
        raw = handle.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")
    return scan_text(text, path)


def tracked_files():
    """Names of tracked files, decoded with the filesystem encoding (non-UTF-8 names stay openable)."""
    out = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True).stdout
    return [os.fsdecode(p) for p in out.split(b"\0") if p]


def main(argv=None):
    """Scan the given or tracked files and their names; exit code 1 on a forbidden character."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", nargs="*", help="files to scan (default: all tracked files)")
    args = parser.parse_args(argv)

    failed = False
    for path in args.files or tracked_files():
        for _, _, cp in scan_text("x" + path, path):  # names too; the "x" means no BOM is allowed
            failed = True
            print("ERROR %s: invisible/bidi character U+%04X in the file name" % (ascii(path), cp))
        if os.path.isdir(path) or os.path.islink(path):  # submodule entries, symlinks
            continue
        try:
            findings = scan_file(path)
        except OSError as exc:
            failed = True
            print("ERROR %s: cannot read file (%s)" % (path, exc.strerror or exc))
            continue
        for line, col, cp in findings:
            failed = True
            print("ERROR %s:%d:%d invisible/bidi character U+%04X" % (path, line, col, cp))
    if failed:
        return 1
    print("unicode OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
