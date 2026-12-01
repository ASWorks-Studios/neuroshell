"""
NeuroShell Unit Tests — Extensions + Learning
Tests for plugin system, pattern learner, predictor, clipboard, themes.
"""

import os
import sys
import json
import tempfile
import shutil
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestPatternLearner(unittest.TestCase):
    """Tests for learning/pattern_learner.py."""

    def test_predict_next(self):
        """Test next command prediction from patterns."""
        from learning.pattern_learner import PatternLearner

        mock_history = MagicMock()

        # Simulate history records
        class Record:
            def __init__(self, command, cwd=".", timestamp=0):
                self.command = command
                self.cwd = cwd
                self.timestamp = timestamp

        mock_history.get_recent.return_value = [
            Record("git add ."),
            Record("git commit -m 'update'"),
            Record("git push"),
            Record("git add ."),
            Record("git commit -m 'update'"),
            Record("git push"),
            Record("git add ."),
            Record("git commit -m 'update'"),
        ]

        learner = PatternLearner(mock_history)
        learner.learn_from_history()

        prediction = learner.predict_next("git add .")
        self.assertIsNotNone(prediction)
        self.assertIn("git commit", prediction)


class TestPredictor(unittest.TestCase):
    """Tests for learning/predictor.py."""

    def test_markov_prediction(self):
        """Test Markov chain prediction."""
        from learning.predictor import Predictor

        mock_history = MagicMock()

        class Record:
            def __init__(self, command):
                self.command = command

        mock_history.get_recent.return_value = [
            Record("cd project"),
            Record("git pull"),
            Record("npm install"),
            Record("cd project"),
            Record("git pull"),
            Record("npm install"),
        ]

        predictor = Predictor(mock_history)
        predictor.train()

        predictions = predictor.predict("cd project")
        self.assertTrue(len(predictions) > 0)
        self.assertEqual(predictions[0][0], "git pull")


class TestMetrics(unittest.TestCase):
    """Tests for learning/metrics.py."""

    def test_counter(self):
        """Test counter metric."""
        from learning.metrics import MetricsTracker
        m = MetricsTracker()
        m.count("commands")
        m.count("commands")
        stats = m.get_stats()
        self.assertEqual(stats["counters"]["commands"], 2)

    def test_latency(self):
        """Test latency recording."""
        from learning.metrics import MetricsTracker
        m = MetricsTracker()
        m.record_latency("nlp", 3.5)
        m.record_latency("nlp", 4.5)
        stats = m.get_stats()
        self.assertEqual(stats["latencies"]["nlp"]["avg_ms"], 4.0)


class TestThemes(unittest.TestCase):
    """Tests for ui/themes.py."""

    def test_builtin_themes(self):
        """Test built-in theme availability."""
        from ui.themes import ThemeManager
        manager = ThemeManager()
        themes = manager.list_themes()
        names = [t["name"] for t in themes]
        self.assertIn("cyberpunk", names)
        self.assertIn("dracula", names)
        self.assertIn("matrix", names)

    def test_set_theme(self):
        """Test theme switching."""
        from ui.themes import ThemeManager
        manager = ThemeManager()
        self.assertTrue(manager.set_theme("dracula"))
        self.assertEqual(manager.get_active().name, "dracula")

    def test_invalid_theme(self):
        """Test invalid theme name."""
        from ui.themes import ThemeManager
        manager = ThemeManager()
        self.assertFalse(manager.set_theme("nonexistent"))

    def test_theme_colors(self):
        """Test theme color access."""
        from ui.themes import Theme
        theme = Theme(name="test", colors={"primary": "#ff0000"})
        self.assertEqual(theme.get("primary"), "#ff0000")
        # Default fallback
        self.assertIsNotNone(theme.get("success"))


class TestFuzzyMatcher(unittest.TestCase):
    """Tests for cpp_engine/engine.py FuzzyMatcher."""

    def test_levenshtein(self):
        """Test Levenshtein algorithm."""
        from cpp_engine.engine import FuzzyMatcher
        self.assertEqual(FuzzyMatcher._levenshtein("", ""), 0)
        self.assertEqual(FuzzyMatcher._levenshtein("abc", ""), 3)
        self.assertEqual(FuzzyMatcher._levenshtein("abc", "abc"), 0)
        self.assertEqual(FuzzyMatcher._levenshtein("abc", "abd"), 1)


class TestHelpSystem(unittest.TestCase):
    """Tests for help/help_system.py."""

    def test_list_topics(self):
        """Test help topic listing."""
        from help.help_system import HelpSystem
        mock_config = MagicMock()
        mock_config.hints_enabled = True
        help_sys = HelpSystem(mock_config)
        output = help_sys.get_help()
        self.assertIn("translate", output)
        self.assertIn("fix", output)

    def test_specific_topic(self):
        """Test specific help topic."""
        from help.help_system import HelpSystem
        mock_config = MagicMock()
        mock_config.hints_enabled = True
        help_sys = HelpSystem(mock_config)
        output = help_sys.get_help("safety")
        self.assertIn("Safety", output)

    def test_unknown_topic(self):
        """Test unknown help topic."""
        from help.help_system import HelpSystem
        mock_config = MagicMock()
        help_sys = HelpSystem(mock_config)
        output = help_sys.get_help("nonexistent")
        self.assertIn("Unknown", output)


class TestAuditTrailHashChaining(unittest.TestCase):
    """Tests for enterprise audit trail cryptographic hash chaining."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_hash_chain_continuity(self):
        from extensions.enterprise import AuditTrail
        trail = AuditTrail(log_dir=Path(self.temp_dir))
        
        e1 = trail.log("git status", 1, "executed", exit_code=0)
        e2 = trail.log("rm -rf build", 8, "blocked", exit_code=1)
        e3 = trail.log("npm install", 2, "executed", exit_code=0)

        self.assertNotEqual(e1.entry_hash, "")
        self.assertEqual(e2.prev_hash, e1.entry_hash)
        self.assertEqual(e3.prev_hash, e2.entry_hash)
        self.assertNotEqual(e2.entry_hash, e3.entry_hash)


if __name__ == "__main__":
    unittest.main()

