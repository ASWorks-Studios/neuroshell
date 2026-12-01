"""Run existing tests with Path.home redirected to temporary audit state."""
import logging
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

import pytest

with tempfile.TemporaryDirectory(prefix="neuroshell_audit_") as audit_state:
    with patch.object(Path, "home", return_value=Path(audit_state)):
        code = pytest.main(["tests", "-q", "-o", "addopts=", "--tb=short", "-ra",
                            "-k", "not TestKaggleTrainingOrchestrator",
                            "--junitxml=docs/audit_2026_10_26/pytest_results.xml"])
        logging.shutdown()
sys.exit(code)
