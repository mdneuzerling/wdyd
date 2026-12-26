import re
from pathlib import Path

CORE = Path(__file__).parent.parent / "src" / "terracognita"
PYTHON_SPECIFIC = re.compile(r"tree.sitter|jedi|\.py\b|__init__\.py|pyproject|\bpickle\b|\beval\b")


def test_core_knows_nothing_about_python():
    offences = []
    for path in [*CORE.rglob("*.py"), *CORE.rglob("*.js"), *CORE.rglob("*.json")]:
        if "vendor" in path.parts:
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if PYTHON_SPECIFIC.search(line) or re.match(r"\s*(from|import) terracognita_python", line):
                offences.append(f"{path.name}:{number}: {line.strip()}")
    assert offences == []
