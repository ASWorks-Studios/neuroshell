"""
Unit and integration tests for NeuroShell Dual RAG, Recursive Learning Engine,
Kaggle Training Orchestrator, and Recon Toolchains.
"""


import pytest

from editions.standard.dev_patterns import translate_dev_intent
from scripts.train.kaggle_trainer import KaggleTrainer


class TestRetiredRAGEngine:
    def test_no_database_created_or_modified(self, tmp_path):
        from core.retired_features import RetiredFeatureError
        from intelligence.rag_engine import DualRAGEngine
        for exists in (False, True):
            path = tmp_path / "rag.db"
            if exists:
                path.write_bytes(b"preserve legacy data")
            with pytest.raises(RetiredFeatureError):
                DualRAGEngine(db_path=path)
            assert path.exists() == exists
            if exists:
                assert path.read_bytes() == b"preserve legacy data"









class TestStandardDevPatterns:
    """Test suite for developer intent translations."""

    def test_polyglot_and_git_translations(self):
        assert translate_dev_intent("undo commit") == "git reset --soft HEAD~1"
        assert translate_dev_intent("soft undo") == "git reset --soft HEAD~1"
        assert translate_dev_intent("revert commit 1234abc") == "git revert --no-edit 1234abc"
        assert translate_dev_intent("git reflog") == "git reflog -n 15"
        assert translate_dev_intent("delete repo user/repo") == "gh repo delete user/repo --yes"
        assert translate_dev_intent("run main.py") == "run main.py"
        assert translate_dev_intent("compile main.cpp") == "compile main.cpp"


class TestKaggleTrainingOrchestrator:
    """Test suite for Kaggle CLI training orchestrator logic."""

    def test_kaggle_auth_check(self, monkeypatch):
        from types import SimpleNamespace
        monkeypatch.setattr("scripts.train.kaggle_trainer.subprocess.run", lambda *a, **k:
                            SimpleNamespace(stdout="username: test-user\n", stderr="", returncode=0))
        ok, msg = KaggleTrainer.check_auth()
        assert ok
        assert "test-user" in msg

    def test_kaggle_status_check(self, monkeypatch):
        from types import SimpleNamespace
        monkeypatch.setattr("scripts.train.kaggle_trainer.subprocess.run", lambda *a, **k:
                            SimpleNamespace(stdout="KernelWorkerStatus.COMPLETE", stderr="", returncode=0))
        st = KaggleTrainer.get_status()
        assert st == "COMPLETE"
