"""
Comprehensive Test Suite for NeuroShell Tier-1 Advanced Enhancements:
- Semantic Workspace Graph Engine (intelligence/project_graph.py)
- Unified Terminal Harvester Pipeline (operations/harvester.py)
- Interactive Terminal Viewport Pager (operations/pager.py)
- Retired autonomous agent boundaries (intelligence/agent.py)
- Translator Workspace Manifest Resolution & Dynamic Harvest Patterns (intelligence/translator.py)
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from intelligence.agent import AgentPlan, AgentPlanner, AgentStep
from intelligence.project_graph import WorkspaceProjectGraph
from intelligence.translator import Translator
from operations.downloader import DownloadResult, UniversalDownloader
from operations.pager import TerminalPager
from ui.table_formatter import AutoArranger, render_execution_frame


class TestWorkspaceProjectGraph(unittest.TestCase):
    """Test suite for semantic workspace scanner."""

    def test_node_manifest_scanning(self):
        """Node project detects package manager, scripts, and framework."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            pkg_data = {
                "name": "my-web-app",
                "scripts": {"dev": "next dev", "build": "next build", "test": "jest"},
                "dependencies": {"next": "^14.0.0", "react": "^18.0.0"}
            }
            (tmppath / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")
            (tmppath / "pnpm-lock.yaml").write_text("", encoding="utf-8")

            manifest = WorkspaceProjectGraph.get_manifest(tmppath)
            self.assertEqual(manifest.project_type, "node")
            self.assertEqual(manifest.package_manager, "pnpm")
            self.assertEqual(manifest.framework, "next")
            self.assertIn("dev", manifest.scripts)

            # Test deterministic action resolutions
            dev_cmd = WorkspaceProjectGraph.resolve_action("start dev server", tmppath)
            self.assertEqual(dev_cmd, "pnpm run dev")

            test_cmd = WorkspaceProjectGraph.resolve_action("run unit tests", tmppath)
            self.assertEqual(test_cmd, "pnpm test")

            build_cmd = WorkspaceProjectGraph.resolve_action("build the project", tmppath)
            self.assertEqual(build_cmd, "pnpm run build")

    def test_python_manifest_scanning(self):
        """Python project detects framework, venv, and test commands."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            pyproject = tmppath / "pyproject.toml"
            pyproject.write_text("[project]\nname = 'api'\ndependencies = ['fastapi', 'uvicorn']\n", encoding="utf-8")
            (tmppath / "uv.lock").write_text("", encoding="utf-8")

            # Fake venv
            venv_dir = tmppath / ".venv"
            venv_scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
            venv_scripts.mkdir(parents=True, exist_ok=True)
            act_file = venv_scripts / ("activate.bat" if os.name == "nt" else "activate")
            act_file.write_text("", encoding="utf-8")

            manifest = WorkspaceProjectGraph.get_manifest(tmppath)
            self.assertEqual(manifest.project_type, "python")
            self.assertEqual(manifest.package_manager, "uv")
            self.assertEqual(manifest.framework, "fastapi")
            self.assertIsNotNone(manifest.venv_path)

            dev_cmd = WorkspaceProjectGraph.resolve_action("start dev server", tmppath)
            self.assertEqual(dev_cmd, "uvicorn main:app --reload")

            test_cmd = WorkspaceProjectGraph.resolve_action("run test suite", tmppath)
            self.assertEqual(test_cmd, "python -m pytest")

    def test_docker_compose_service_resolution(self):
        """Docker compose services resolve directly to compose commands."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            compose_text = """
services:
  postgres:
    image: postgres:16
    ports:
      - "5432:5432"
  redis:
    image: redis:alpine
            """
            (tmppath / "docker-compose.yml").write_text(compose_text, encoding="utf-8")

            manifest = WorkspaceProjectGraph.get_manifest(tmppath)
            self.assertIn("postgres", manifest.docker_services)
            self.assertIn("redis", manifest.docker_services)

            cmd_pg = WorkspaceProjectGraph.resolve_action("start postgres database", tmppath)
            self.assertEqual(cmd_pg, "docker compose up -d postgres")


class TestTerminalHarvesterRetirement(unittest.TestCase):
    def test_constructor_has_no_side_effects(self):
        from core.retired_features import RetiredFeatureError
        from operations.harvester import TerminalHarvester
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RetiredFeatureError):
                TerminalHarvester(dest_dir=Path(tmp) / "must-not-create")
            self.assertEqual(list(Path(tmp).iterdir()), [])


class TestTerminalPager(unittest.TestCase):
    """Test suite for interactive viewport pager."""

    def test_pager_line_navigation_and_search(self):
        """Pager cursor movement bounds and search matching."""
        lines = [f"Output Log Line #{i} - status=healthy" for i in range(100)]
        lines[42] = "Fatal Error: Connection timeout in worker thread"

        pager = TerminalPager(lines, title="Test Viewport")
        self.assertEqual(len(pager.raw_lines), 100)

        # Test cursor movement
        pager._move_cursor(10, viewport_height=20)
        self.assertEqual(pager.selected_line, 10)

        # Test search term match
        pager.search_term = "Fatal Error"
        for i, line in enumerate(pager.raw_lines):
            if "fatal error" in line.lower():
                pager.selected_line = i
                break
        self.assertEqual(pager.selected_line, 42)

        # Test line inspection
        pager._inspect_current_line()
        self.assertIn("Fatal exception or command error", pager.ai_insight)


class TestAgentPlannerRetirement(unittest.TestCase):
    """Legacy agent entry points must not plan, heal, or execute commands."""

    def test_planning_never_calls_model(self):
        model = MagicMock()
        planner = AgentPlanner(llm_client=model)
        self.assertIsNone(planner.plan("Install a missing module and rerun my script"))
        self.assertEqual(model.mock_calls, [])
        self.assertFalse(hasattr(planner, "_diagnose_and_heal"))

    def test_legacy_execution_is_rejected_without_side_effects(self):
        for entry in ("execute", "execute_plan"):
            with self.subTest(entry=entry):
                executor = MagicMock()
                planner = AgentPlanner(executor=executor)
                plan = AgentPlan(task="Build and run", steps=[
                    AgentStep(order=1, action="shell", command="echo start"),
                ])
                with self.assertRaisesRegex(RuntimeError, "retired"):
                    getattr(planner, entry)(plan)
                self.assertEqual(executor.mock_calls, [])
                self.assertEqual(plan.steps[0].status, "pending")

    def test_legacy_auto_healing_cannot_install_or_retry(self):
        executor = MagicMock()
        callback = MagicMock(return_value=True)
        planner = AgentPlanner(executor=executor)
        with self.assertRaisesRegex(RuntimeError, "retired"):
            planner.execute_plan(AgentPlan(task="Fix missing requests"),
                                 auto_heal=True, callback=callback)
        self.assertEqual(executor.mock_calls, [])
        callback.assert_not_called()


class TestTranslatorSemanticIntegration(unittest.TestCase):
    """Test suite ensuring project graph and harvest patterns route dynamically."""

    def setUp(self):
        self.llm = MagicMock()
        self.context = MagicMock()
        self.history = MagicMock()
        self.context.get_context_summary.return_value = "os=Windows"
        self.history.search_commands.return_value = []
        self.history.get_recent.return_value = []
        self.translator = Translator(self.llm, self.context, self.history)

    def test_harvest_intent_translation(self):
        res = self.translator.translate("harvest all pdfs from https://example.invalid")
        self.assertFalse(res.has_command)
        self.assertEqual(res.source, "retired")

    def test_paper_download_intent_translation(self):
        """NL paper download prompt routes to operations.downloader paper."""
        prompt = 'download paper "Attention is all you need"'
        res = self.translator.translate(prompt)
        self.assertTrue(res.has_command)
        self.assertIn("operations.downloader", res.command)
        self.assertIn("paper", res.command)
        self.assertIn("Attention is all you need", res.command)

    def test_direct_app_download_intent_translation(self):
        """NL direct app download prompt routes to operations.downloader without hardcoding."""
        prompt = "download chrome"
        res = self.translator.translate(prompt)
        self.assertTrue(res.has_command)
        self.assertIn("operations.downloader", res.command)
        self.assertIn("chrome", res.command)


class TestAutoArrangerSubsystem(unittest.TestCase):
    """Test suite for Intelligent Output Auto-Arranger."""

    def setUp(self):
        self.arranger = AutoArranger()
        self.render_frame = render_execution_frame

    def test_json_array_auto_arrangement(self):
        """Array of JSON dicts turns into an adaptive Unicode box table."""
        payload = json.dumps([
            {"id": "1", "name": "Alpha", "status": "online"},
            {"id": "2", "name": "Beta", "status": "offline"},
        ])
        output = self.arranger.arrange(payload)
        self.assertIn("Alpha", output)
        self.assertIn("Beta", output)
        self.assertIn("online", output)
        self.assertIn("╭", output)
        self.assertIn("╰", output)

    def test_json_object_property_card(self):
        """Single JSON object turns into a Key-Value properties card."""
        payload = json.dumps({"service": "postgres", "port": 5432, "active": True})
        output = self.arranger.arrange(payload)
        self.assertIn("service", output)
        self.assertIn("postgres", output)
        self.assertIn("PROPERTY", output)
        self.assertIn("VALUE", output)

    def test_markdown_table_auto_arrangement(self):
        """Markdown table syntax converts into clean box borders."""
        md = "| Tool | Version |\n|---|---|\n| git | 2.45 |\n| gh | 2.50 |"
        output = self.arranger.arrange(md)
        self.assertIn("git", output)
        self.assertIn("2.45", output)
        self.assertIn("╭", output)

    def test_key_value_block_auto_arrangement(self):
        """Key: Value line blocks convert into Property Card."""
        kv = "Hostname: server-01\nOS: Ubuntu 24.04\nStatus: running\nUptime: 14 days"
        output = self.arranger.arrange(kv)
        self.assertIn("Hostname", output)
        self.assertIn("server-01", output)
        self.assertIn("running", output)

    def test_execution_frame_rendering(self):
        """Execution frames wrap command results with duration and status badges."""
        framed = self.render_frame("git status", "On branch main\nnothing to commit", exit_code=0, duration_s=0.05)
        self.assertIn("⌬ git status", framed)
        self.assertIn("On branch main", framed)
        self.assertIn("Exit 0", framed)
        self.assertIn("50ms", framed)


class TestDynamicDownloaderCapabilities(unittest.TestCase):
    """Test suite for UniversalDownloader dynamic resolvers."""

    def setUp(self):
        from operations.downloader import UniversalDownloader
        self.downloader = UniversalDownloader()

    @patch("operations.downloader.subprocess.run")
    def test_dynamic_package_resolution(self, mock_run):
        """WinGet search output is parsed dynamically into package ID."""
        fake_stdout = """
Name       Id                   Version    Match        Source
--------------------------------------------------------------
Blender    BlenderFoundation.Blender 5.2.2              winget
        """
        mock_run.return_value = MagicMock(returncode=0, stdout=fake_stdout)
        with patch("operations.downloader.platform.system", return_value="Windows"):
            pkg_id = self.downloader._resolve_package_dynamically("blender")
        self.assertIsNotNone(pkg_id)
        self.assertIn("Blender", pkg_id)

    @patch("operations.downloader.urlopen")
    @patch.object(UniversalDownloader, "_download_file_url")
    def test_search_and_download_paper_arxiv(self, mock_dl, mock_urlopen):
        """arXiv search resolves title and invokes streaming download for direct PDF."""
        fake_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/1706.03762v7</id>
            <title>Attention Is All You Need</title>
          </entry>
        </feed>"""
        mock_resp = MagicMock()
        mock_resp.read.return_value = fake_xml
        mock_resp.__enter__.return_value = mock_resp
        mock_urlopen.return_value = mock_resp

        mock_dl.return_value = DownloadResult(
            success=True,
            target="https://arxiv.org/pdf/1706.03762v7.pdf",
            target_type="file",
            bytes_downloaded=1000,
        )

        res = self.downloader._search_and_download_paper("Attention Is All You Need")
        self.assertTrue(res.success)
        mock_dl.assert_called_once()
        self.assertIn("1706.03762v7.pdf", mock_dl.call_args[0][0])

    @patch("operations.downloader.subprocess.run")
    @patch.object(UniversalDownloader, "_download_git_repo")
    def test_search_and_download_repo_via_gh(self, mock_clone, mock_run):
        """GitHub search resolves repository and calls git clone."""
        mock_run.return_value = MagicMock(returncode=0, stdout=json.dumps([{"fullName": "huggingface/transformers", "description": "Transformers library"}]))
        mock_clone.return_value = DownloadResult(
            success=True,
            target="https://github.com/huggingface/transformers.git",
            target_type="repo",
        )

        res = self.downloader._search_and_download_repo("transformers")
        self.assertTrue(res.success)
        mock_clone.assert_called_once()
        self.assertEqual(mock_clone.call_args[0][0], "huggingface/transformers")


if __name__ == "__main__":
    unittest.main()
