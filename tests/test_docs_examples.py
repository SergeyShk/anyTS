"""The examples of the documentation: every Code block of a page runs, and gives its Result"""

import subprocess
import sys
from pathlib import Path

import matplotlib
import pytest

from anyts.testing import example_errors

DOCS = Path(__file__).parents[1] / "docs"
PAGES = sorted(
    page for page in DOCS.rglob("*.md") if "``` python\n" in page.read_text(encoding="utf-8")
)


@pytest.mark.examples
@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(DOCS)))
def test_examples_give_their_results(page, tmp_path):
    # A page runs in an interpreter of its own, without the modules the tests have imported
    completed = subprocess.run(
        [sys.executable, __file__, str(page)],
        capture_output=True,
        check=False,
        cwd=tmp_path,
        encoding="utf-8",
    )
    assert completed.returncode == 0, completed.stderr


if __name__ == "__main__":
    matplotlib.use("Agg")
    errors = example_errors(Path(sys.argv[1]).read_text(encoding="utf-8"))
    sys.exit("\n".join(errors) or None)
