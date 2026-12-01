"""Run pytest without reading or modifying the operator's home/configuration."""
import logging
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def main():
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    import pytest
    with tempfile.TemporaryDirectory(prefix='neuroshell_test_', ignore_cleanup_errors=True) as state:
        os.environ['NEUROSHELL_DATA_DIR'] = state
        with patch.object(Path, 'home', return_value=Path(state)):
            code = pytest.main(sys.argv[1:] or ['tests', '-q', '--tb=short'])
            logging.shutdown()
    return code

if __name__ == '__main__':
    raise SystemExit(main())
