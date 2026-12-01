"""
Regression coverage for local terminal routing; browser routes are retired.
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestMainRoutingRegressions(unittest.TestCase):
    def _make_shell(self):
        from main import NeuroShell

        shell = NeuroShell.__new__(NeuroShell)
        shell.tracer = MagicMock()
        shell.tracer.start_trace.return_value = "cid-123"
        shell.metrics = MagicMock()
        shell._command_count = 0
        shell._degraded = False
        shell.ui = MagicMock()
        return shell

    def test_pipelines_command_uses_pipeline_builder(self):
        shell = self._make_shell()
        shell.pipeline_builder = MagicMock()
        shell.pipeline_builder.list_templates.return_value = ["alpha", "beta"]

        with patch("builtins.print") as mock_print:
            shell.process_input("pipelines")

        shell.pipeline_builder.list_templates.assert_called_once_with()
        shell.tracer.end_trace.assert_called_once_with("cid-123")
        rendered = " ".join(
            " ".join(str(arg) for arg in call.args)
            for call in mock_print.call_args_list
        )
        self.assertIn("alpha", rendered)
        self.assertIn("beta", rendered)
        self.assertIn("Total: 2 templates", rendered)

    def test_pipelines_command_handles_missing_builder_gracefully(self):
        shell = self._make_shell()

        shell.process_input("pipelines")

        shell.ui.print_error.assert_called_once()
        self.assertIn(
            "Pipeline builder unavailable",
            shell.ui.print_error.call_args.args[0],
        )
        shell.tracer.end_trace.assert_called_once_with("cid-123")

    def test_raw_shell_mode_uses_phrase_dictionary_translate(self):
        shell = self._make_shell()
        shell.config = SimpleNamespace(raw_shell_mode=True)
        shell.phrase_dict = MagicMock()
        shell.phrase_dict.translate.return_value = {
            "command": "dir",
            "confidence": 0.95,
        }
        shell._handle_shell_command = MagicMock()

        shell._handle_natural_language(
            "list files",
            entities=MagicMock(),
            intent=MagicMock(),
            cid="cid-raw",
        )

        shell.phrase_dict.translate.assert_called_once_with("list files")
        shell._handle_shell_command.assert_called_once_with("dir", "cid-raw")
        shell.ui.print_error.assert_not_called()

    def test_raw_shell_mode_reports_when_dictionary_has_no_match(self):
        shell = self._make_shell()
        shell.config = SimpleNamespace(raw_shell_mode=True)
        shell.phrase_dict = MagicMock()
        shell.phrase_dict.translate.return_value = None
        shell._handle_shell_command = MagicMock()

        shell._handle_natural_language(
            "unknown request",
            entities=MagicMock(),
            intent=MagicMock(),
            cid="cid-raw",
        )

        shell.ui.print_error.assert_called_once()
        self.assertIn("Raw Shell Mode", shell.ui.print_error.call_args.args[0])
        shell._handle_shell_command.assert_not_called()




if __name__ == "__main__":
    unittest.main()
