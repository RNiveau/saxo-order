import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

import boto3
import pytest

ROOT = Path(__file__).parents[2]
TASK_ROOT = "${LAMBDA_TASK_ROOT}/"

SMOKE_TEST = """
import json, os, sys
os.environ["TELEGRAM_WEBHOOK_SECRET"] = "secret"
os.environ["TELEGRAM_TRADER_ID"] = "1"
import model
from telegram_bot.commands import HELP
from telegram_bot.handler import handler
from telegram_bot.reader import PARIS

if getattr(model, "__file__", None) is not None:
    sys.exit("model/__init__.py must not be used")
if handler({"headers": {}}, None)["statusCode"] != 403:
    sys.exit("a call without secret must be refused")
"""


def _copies() -> List[Tuple[str, str]]:
    instructions = re.findall(
        r"^\s*(?:COPY|ADD)\b.*$",
        (ROOT / "Dockerfile.bot").read_text(),
        re.MULTILINE | re.IGNORECASE,
    )
    copies = []
    for instruction in instructions:
        _, source, destination = instruction.split()
        copies.append((source, destination.removeprefix(TASK_ROOT)))
    return copies


def test_only_the_needed_python_files_are_copied():
    bot_files = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "telegram_bot").glob("*.py")
    }

    assert {source for source, _ in _copies()} == bot_files | {
        "model/enum.py",
        "model/enum_with_get_value.py",
        "model/workflow.py",
    }


@pytest.fixture
def image_root(tmp_path: Path) -> Path:
    for source, destination in _copies():
        target = tmp_path / destination
        target.parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / source, target)
    return tmp_path


def test_runs_with_the_copied_files_only(image_root):
    """-S skips the .pth file that puts the project itself on the path."""
    site_packages = Path(boto3.__file__).parents[1]

    result = subprocess.run(
        [sys.executable, "-S", "-c", SMOKE_TEST],
        cwd=image_root,
        env={"PYTHONPATH": str(site_packages)},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
