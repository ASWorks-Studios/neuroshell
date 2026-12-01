"""
Comprehensive Test Suite for Advanced Terminal Capabilities:
- Adaptive Table & Output Presentation Engine (ui/table_formatter.py)
- Universal Terminal Downloader Engine (operations/downloader.py)
- Multi-Site Web Scraper & Harvester (operations/scraper.py)
- Dynamic Intelligence Translations for Downloads and Scraping (intelligence/translator.py)
"""

import io
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.response import addinfourl

from intelligence.translator import Translator
from operations.downloader import UniversalDownloader
from ui.table_formatter import AdaptiveTableFormatter, strip_ansi


class TestAdaptiveTableFormatter(unittest.TestCase):
    """Test suite for responsive terminal table layout engine."""

    def setUp(self):
        self.headers = ["Repository", "Access", "Description", "Updated"]
        self.rows = [
            ["facebook/react", "public", "The library for web and native user interfaces with rich components", "2026-04-10T14:22:00Z"],
            ["my-org/private-repo", "private", "Internal confidential system backend microservices orchestration", "2026-03-01T09:15:30Z"],
            ["minimal", "public", "Short", "2026-01-01T00:00:00Z"]
        ]

    def test_wide_terminal_rendering(self):
        """Tables render cleanly without artificial truncation on wide consoles."""
        formatter = AdaptiveTableFormatter(style="rounded", max_width=120)
        output = formatter.render_table(self.headers, self.rows)
        lines = output.splitlines()

        # Check box border presence
        clean_first = strip_ansi(lines[0])
        clean_last = strip_ansi(lines[-1])
        self.assertTrue(clean_first.strip().startswith("╭"))
        self.assertTrue(clean_last.strip().startswith("╰"))
        # Verify all headers are present
        header_line = strip_ansi(lines[1])
        self.assertIn("Repository", header_line)
        self.assertIn("Access", header_line)
        self.assertIn("Description", header_line)
        self.assertIn("Updated", header_line)

        # Width of all lines should not exceed max_width + margin
        for line in lines:
            self.assertLessEqual(len(strip_ansi(line)), 125)

    def test_narrow_terminal_truncation(self):
        """Tables adaptively truncate auxiliary descriptions when terminal is narrow."""
        formatter = AdaptiveTableFormatter(style="rounded", max_width=65)
        output = formatter.render_table(self.headers, self.rows)
        lines = output.splitlines()

        for line in lines:
            self.assertLessEqual(len(strip_ansi(line)), 70)

        # Truncation ellipsis should be present on long descriptions
        self.assertTrue(any("..." in strip_ansi(line) for line in lines))

    def test_ascii_border_mode(self):
        """ASCII borders are rendered cleanly when ascii style is requested."""
        formatter = AdaptiveTableFormatter(style="ascii", max_width=80)
        output = formatter.render_table(self.headers, self.rows)
        lines = output.splitlines()

        clean_first = strip_ansi(lines[0]).strip()
        clean_last = strip_ansi(lines[-1]).strip()
        clean_header = strip_ansi(lines[1]).strip()
        self.assertTrue(clean_first.startswith("+"))
        self.assertTrue(clean_last.startswith("+"))
        self.assertTrue(clean_header.startswith("|"))

    def test_tsv_and_csv_stream_parsing(self):
        """TSV/CSV raw terminal streams are cleanly converted into box-drawing tables."""
        tsv_data = (
            "org/repo-one\tpublic\tMain api server\t2026-04-01\n"
            "org/repo-two\tprivate\tCore auth engine\t2026-04-02\n"
        )
        formatter = AdaptiveTableFormatter(style="rounded", max_width=90)
        table = formatter.format_tsv(tsv_data, title="Repos")
        clean_table = strip_ansi(table)
        self.assertIn("repo-one", clean_table)
        self.assertIn("repo-two", clean_table)
        self.assertIn("Core auth engine", clean_table)

    def test_timestamp_and_badge_formatting(self):
        """Color badges and timestamps format correctly."""
        formatter = AdaptiveTableFormatter()
        pub_cell = formatter._colorize_cell("public", 2)
        self.assertIn("public", pub_cell)
        priv_cell = formatter._colorize_cell("private", 2)
        self.assertIn("private", priv_cell)

        ts_cell = formatter._colorize_cell("2026-10-12T00:15:30Z", 3)
        self.assertIn("2026-10-12", ts_cell)


class TestUniversalDownloader(unittest.TestCase):
    """Test suite for universal downloading engine across files, apps, and repos."""

    def setUp(self):
        self.downloader = UniversalDownloader()

    def test_git_repo_url_detection(self):
        """Downloader accurately detects git repository URLs."""
        self.assertTrue(self.downloader._is_git_target("https://github.com/torvalds/linux.git"))
        self.assertTrue(self.downloader._is_git_target("https://github.com/torvalds/linux"))
        self.assertTrue(self.downloader._is_git_target("git@github.com:torvalds/linux.git"))
        self.assertFalse(self.downloader._is_git_target("https://example.com/document.pdf"))
        self.assertFalse(self.downloader._is_git_target("https://example.com/archive.zip"))

    @patch("subprocess.run")
    def test_git_clone_dispatch(self, mock_subproc):
        """Git URLs trigger subprocess clone commands."""
        mock_subproc.return_value = MagicMock(returncode=0, stderr="")
        with tempfile.TemporaryDirectory() as tmpdir:
            res = self.downloader.download("https://github.com/torvalds/linux.git", destination=tmpdir, show_progress=False)
            self.assertTrue(res.success)
            self.assertEqual(res.target_type, "repo")
            mock_subproc.assert_called_once()
            args = mock_subproc.call_args[0][0]
            self.assertEqual(args[0], "git")
            self.assertEqual(args[1], "clone")

    def test_cross_platform_app_alias_resolution(self):
        """Applications resolve to known package aliases."""
        self.assertIn("vscode", self.downloader.APP_ALIASES)
        self.assertEqual(self.downloader.APP_ALIASES["vscode"]["win"], "Microsoft.VisualStudioCode")
        self.assertEqual(self.downloader.APP_ALIASES["vscode"]["mac"], "visual-studio-code")
        self.assertEqual(self.downloader.APP_ALIASES["vscode"]["linux"], "code")

        self.assertIn("chrome", self.downloader.APP_ALIASES)
        self.assertEqual(self.downloader.APP_ALIASES["chrome"]["win"], "Google.Chrome")

    @patch("operations.downloader.urlopen")
    def test_file_download_with_sha256(self, mock_urlopen):
        """Direct file streaming computes SHA-256 and handles content headers."""
        fake_content = b"NeuroShell Test File Payload 1234567890"
        headers = {
            "Content-Length": str(len(fake_content)),
            "Content-Disposition": 'attachment; filename="test_doc.pdf"'
        }
        mock_urlopen.side_effect = [
            addinfourl(io.BytesIO(b""), headers, "https://example.com/test_doc.pdf", code=200),
            addinfourl(io.BytesIO(fake_content), headers, "https://example.com/test_doc.pdf", code=200),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            res = self.downloader.download(
                "https://example.com/test_doc.pdf",
                destination=tmpdir,
                show_progress=False
            )
            self.assertTrue(res.success)
            self.assertEqual(res.target_type, "file")
            self.assertEqual(res.bytes_downloaded, len(fake_content))
            self.assertEqual(len(res.sha256), 64)
            self.assertTrue(res.destination.exists())


class TestWebScraperRetirement(unittest.TestCase):
    def test_constructor_rejects_without_fetching(self):
        from core.retired_features import RetiredFeatureError
        from operations.scraper import WebScraper
        with self.assertRaises(RetiredFeatureError):
            WebScraper()



class TestIntelligenceTranslationDynamicIntents(unittest.TestCase):
    """Test suite ensuring natural language download and scrape intents resolve dynamically."""

    def setUp(self):
        self.llm = MagicMock()
        self.context = MagicMock()
        self.history = MagicMock()
        self.context.get_context_summary.return_value = "os=Windows"
        self.history.search_commands.return_value = []
        self.history.get_recent.return_value = []
        self.translator = Translator(self.llm, self.context, self.history)

    def test_file_download_intent_translation(self):
        """NL prompts for downloading files route directly to operations.downloader."""
        prompt = "download file from https://example.com/papers/research.pdf"
        res = self.translator.translate(prompt)
        self.assertTrue(res.has_command)
        self.assertIn("operations.downloader", res.command)
        self.assertIn("https://example.com/papers/research.pdf", res.command)

    def test_repo_download_intent_translation(self):
        """NL prompts for downloading git repositories route to operations.downloader."""
        prompt = "download git repo https://github.com/torvalds/linux"
        res = self.translator.translate(prompt)
        self.assertTrue(res.has_command)
        self.assertIn("operations.downloader", res.command)
        self.assertIn("https://github.com/torvalds/linux", res.command)

    def test_app_install_intent_translation(self):
        """NL prompts for downloading terminal/desktop applications route to app installer."""
        prompt = "download app vscode"
        res = self.translator.translate(prompt)
        self.assertTrue(res.has_command)
        self.assertIn("operations.downloader", res.command)
        self.assertIn("vscode", res.command)

    def test_web_scrape_intent_translation(self):
        result = self.translator.translate("scrape data from https://example.test")
        self.assertFalse(result.has_command)
        self.assertEqual(result.source, "retired")

    def test_table_scraping_intent_translation(self):
        result = self.translator.translate("extract tables from https://example.test")
        self.assertFalse(result.has_command)
        self.assertEqual(result.source, "retired")


if __name__ == "__main__":
    unittest.main()
