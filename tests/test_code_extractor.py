from __future__ import annotations

import pytest

from core.code_extractor import extract_code


def test_plain_code_is_returned_untouched():
    code = "def add(a, b):\n    return a + b\n"
    assert extract_code(code, "auto") == "def add(a, b):\n    return a + b"


def test_leading_indentation_of_plain_code_is_preserved():
    code = "    result = compute()\n    return result"
    assert extract_code(code) == code


def test_single_fence_is_unwrapped():
    response = "Here is the code:\n```python\nprint('hello')\n```\nDone."
    assert extract_code(response) == "print('hello')"


def test_fence_preserves_indentation_and_blank_lines():
    response = "```python\ndef f():\n    x = 1\n\n    return x\n```"
    assert extract_code(response) == "def f():\n    x = 1\n\n    return x"


def test_common_indentation_from_nested_fence_is_removed():
    response = "1. Step one:\n\n   ```js\n   const x = 1;\n   console.log(x);\n   ```\n"
    assert extract_code(response) == "const x = 1;\nconsole.log(x);"


def test_unclosed_fence_uses_the_rest_of_the_response():
    response = "```python\nprint('still here')\n"
    assert extract_code(response) == "print('still here')"


def test_multiple_named_files_keep_markers():
    response = (
        "```src/main.py\nprint('main')\n```\n"
        "```src/util.py\ndef helper():\n    return 1\n```"
    )
    result = extract_code(response, "auto")
    assert "=== src/main.py ===" in result
    assert "=== src/util.py ===" in result
    assert "print('main')" in result
    assert "def helper():" in result


def test_multiple_unnamed_blocks_are_concatenated_in_order():
    response = "```html\n<div></div>\n```\n```css\n.a { color: red; }\n```"
    result = extract_code(response, "auto")
    assert result == "<div></div>\n\n.a { color: red; }"


def test_single_strategy_picks_largest_block():
    response = "```\nsmall\n```\n```\na much larger block\nwith two lines\n```"
    assert extract_code(response, "single") == "a much larger block\nwith two lines"


def test_multi_strategy_labels_unnamed_blocks():
    response = "```\nfirst\n```\n```\nsecond\n```"
    result = extract_code(response, "multi")
    assert result == "=== file-1 ===\nfirst\n\n=== file-2 ===\nsecond"


def test_raw_strategy_returns_everything():
    response = "intro\n```python\nprint(1)\n```\noutro"
    assert extract_code(response, "raw") == response


def test_empty_response_returns_empty():
    assert extract_code("") == ""
    assert extract_code("   \n\t ") == ""


def test_empty_fence_returns_empty():
    assert extract_code("```python\n```") == ""


def test_empty_strategy_is_rejected():
    with pytest.raises(ValueError):
        extract_code("code", "nope")


def test_crlf_is_normalised():
    response = "```python\r\nprint(1)\r\n```\r\n"
    assert extract_code(response) == "print(1)"


def test_conversational_wrapper_is_dropped_only_with_fence():
    response = (
        "Sure! Here's what you asked for.\n\n"
        "```python\nvalue = 42\n```\n\n"
        "Let me know if you need anything else."
    )
    assert extract_code(response) == "value = 42"


def test_prose_without_fences_is_not_guessed_at():
    response = "I can't do that. Please provide more detail."
    assert extract_code(response) == response


def test_file_hint_before_fence_is_recognised():
    response = "**app.py**\n```python\nprint('x')\n```\n```util.py\nprint('y')\n```"
    result = extract_code(response, "auto")
    assert "=== app.py ===" in result
    assert "=== util.py ===" in result


def test_filename_in_fence_info_with_language():
    response = "```python file=main.py\nprint(1)\n```\n```python file=util.py\nprint(2)\n```"
    result = extract_code(response, "auto")
    assert "=== main.py ===" in result
    assert "=== util.py ===" in result


def test_inline_triple_backticks_do_not_break_scanning():
    response = "```js\nconst s = '```';\n```"
    assert extract_code(response) == "const s = '```';"


def test_tabs_are_preserved():
    response = "```\n\tif x:\n\t\treturn 1\n```"
    # Common fence/block indentation is removed; relative tabs stay intact.
    assert extract_code(response) == "if x:\n\treturn 1"


def test_code_with_tilde_fences_is_plain_text():
    response = "~~~python\nprint(1)\n~~~"
    assert extract_code(response) == response
