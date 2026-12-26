"""Requirements coverage meta-test.

Enforces that every REQ-### from docs/requirements.md is referenced
in tests/. This file must never be removed or disabled.
Requirements listed under the "Nicht testbare Anforderungen" section
are exempt (they are verified manually, see docs/test-plan.md).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQ_DIR = ROOT / 'docs'
TESTS_DIR = ROOT / 'tests'


def _req_ids() -> set[str]:
    """All REQ-### IDs listed anywhere in docs/requirements.md."""
    text = _requirements_text()
    return set(re.findall(r'REQ-\d{3}', text))


def _requirements_text() -> str:
    return (REQ_DIR / 'requirements.md').read_text(encoding='utf-8')


def _test_text() -> str:
    chunks = []
    for p in sorted(TESTS_DIR.rglob('*.py')):
        chunks.append(p.read_text(encoding='utf-8'))
    return '\n'.join(chunks)


def _non_testable_ids() -> set[str]:
    """REQ-IDs listed under the 'Nicht testbare Anforderungen' heading."""
    text = _requirements_text()
    marker = '## Nicht testbare Anforderungen'
    if marker not in text:
        return set()
    section = text.split(marker, 1)[1]
    # stop at the next '## ' heading, if any
    section = section.split('\n## ', 1)[0]
    return set(re.findall(r'REQ-\d{3}', section))


def test_every_requirement_is_referenced_in_tests():
    req_ids = _req_ids()
    assert req_ids, 'no REQ-### entries found in docs/requirements.md'
    body = _test_text()
    non_testable = _non_testable_ids()
    missing = sorted(
        rid for rid in req_ids if rid not in non_testable and rid not in body
    )
    assert not missing, f'requirements without test reference: {missing}'


def test_requirements_doc_lists_at_least_one_requirement():
    text = _requirements_text()
    assert re.search(r'REQ-\d{3}', text), 'requirements.md has no REQ-### rows'
