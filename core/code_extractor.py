"""Safe extraction of copyable code from model responses.

The system prompt asks the model for raw code, so imperative text is normally
absent.  When fences are present they are honoured, but prose outside fences is
only discarded when it is clearly wrapper text -- multiple named blocks keep
their file markers so multi-file answers survive.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass

from config.defaults import EXTRACTION_STRATEGIES

_OPEN_RE = re.compile(r"^[ \t]{0,3}```([^\n`]*)$")
_CLOSE_RE = re.compile(r"^[ \t]{0,3}```[ \t]*$")
_PATH_RE = re.compile(r"^(?:[\w.-]+/)*[\w.-]+\.[A-Za-z0-9]{1,10}$")
_FILE_HINT_RE = re.compile(
    r"""(?ix)
    (?:file(?:name)?|path)\s*[:=]\s*[`*"']?(?P<name>[^\s`*"']+)
    |
    [*`]{2,3}\s*(?P<bold>[^\s`*]+\.[A-Za-z0-9]{1,10})\s*[*`]{2,3}
    |
    ^\s*(?:\#+|//|--|;)\s*(?P<comment>[\w./\\-]+\.[A-Za-z0-9]{1,10})\s*$
    """
)


@dataclass(frozen=True, slots=True)
class CodeBlock:
    info: str
    content: str
    name: str | None = None


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _strip_outer_blank_lines(text: str) -> str:
    # Only removes blank lines; never touches indentation at the start of code.
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def _name_from_info(info: str) -> str | None:
    info = info.strip().strip("`\"'")
    if not info:
        return None
    for candidate in info.split():
        candidate = candidate.strip("`\"'")
        if _PATH_RE.match(candidate):
            return candidate
    match = _FILE_HINT_RE.search(info)
    if match:
        return match.group("name") or match.group("bold") or match.group("comment")
    return None


def _name_from_context(lines: list[str], index: int) -> str | None:
    for back in range(index - 1, max(-1, index - 3), -1):
        match = _FILE_HINT_RE.search(lines[back].strip())
        if match:
            return match.group("name") or match.group("bold") or match.group("comment")
    return None


def _scan_blocks(text: str) -> list[CodeBlock]:
    lines = text.split("\n")
    blocks: list[CodeBlock] = []
    index = 0
    while index < len(lines):
        opened = _OPEN_RE.match(lines[index])
        if not opened:
            index += 1
            continue
        info = opened.group(1).strip()
        start = index + 1
        cursor = start
        closed = False
        while cursor < len(lines):
            if _CLOSE_RE.match(lines[cursor]):
                closed = True
                break
            cursor += 1
        body = "\n".join(lines[start:cursor])
        # Remove the indentation that belongs to the fence, not the code.
        body = textwrap.dedent(body).strip("\n")
        name = _name_from_info(info) or _name_from_context(lines, index)
        blocks.append(CodeBlock(info=info, content=body, name=name))
        index = cursor + 1 if closed else len(lines)
    return blocks


def extract_code(response: str, strategy: str = "auto") -> str:
    """Return copyable code from *response*.

    Strategies:
      auto   -- one block wins; multiple named blocks are kept with markers,
                multiple unnamed blocks are concatenated in order.
      single -- the largest block (best guess at the main artifact).
      multi  -- every block, separated by ``=== name ===`` markers.
      raw    -- the whole response with only surrounding blank lines removed.
    """
    if strategy not in EXTRACTION_STRATEGIES:
        raise ValueError(f"Unknown extraction strategy: {strategy}")
    if not response or not response.strip():
        return ""
    text = _normalize_newlines(response)
    if strategy == "raw":
        return _strip_outer_blank_lines(text)

    blocks = _scan_blocks(text)
    if not blocks:
        return _strip_outer_blank_lines(text)

    if strategy == "single" or (strategy == "auto" and len(blocks) == 1):
        chosen = blocks[0]
        if strategy == "single" and len(blocks) > 1:
            chosen = max(blocks, key=lambda block: len(block.content))
        return chosen.content

    if strategy == "multi":
        return _join_blocks(blocks, force_markers=True)

    # auto with multiple blocks
    if any(block.name for block in blocks):
        return _join_blocks(blocks, force_markers=True)
    return "\n\n".join(block.content for block in blocks if block.content)


def _join_blocks(blocks: list[CodeBlock], force_markers: bool) -> str:
    parts: list[str] = []
    for position, block in enumerate(blocks, start=1):
        if not block.content:
            continue
        if force_markers:
            name = block.name or f"file-{position}"
            parts.append(f"=== {name} ===\n{block.content}")
        else:
            parts.append(block.content)
    return "\n\n".join(parts)
