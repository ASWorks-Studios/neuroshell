"""
Unit tests for Dynamic GitHub Identity, CLI resolution, and Smart Open integration.
"""

import json
import unittest
from unittest.mock import patch, MagicMock

from operations.github_access import (
    GitHubIdentity,
    GitHubIdentityResolver,
    get_github_identity,
    get_github_install_command,
)
from intelligence.smart_open import SmartOpenEngine
from intelligence.translator import Translator


class TestGitHubDynamicIntegration(unittest.TestCase):
    """Tests dynamic GitHub profile and repo resolution."""

    def setUp(self):
        GitHubIdentityResolver.clear_cache()

    def tearDown(self):
        GitHubIdentityResolver.clear_cache()

    @patch("operations.github_access.GitHubAccessManager._gh_path", return_value="C:\\Program Files\\GitHub CLI\\gh.exe")
    @patch("subprocess.run")
    def test_authenticated_gh_identity(self, mock_run, mock_gh_path):
        """gh api user output successfully populates GitHubIdentity."""
        user_data = {
            "login": "octocat",
            "name": "The Octocat",
            "html_url": "https://github.com/octocat",
        }
        # First call is gh --version, second call is gh api user
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="gh version 2.67.0 (2025-01-01)\n", stderr=""),
            MagicMock(returncode=0, stdout=json.dumps(user_data), stderr=""),
        ]

        identity = GitHubIdentityResolver.resolve(force_refresh=True)
        self.assertTrue(identity.cli_installed)
        self.assertTrue(identity.authenticated)
        self.assertEqual(identity.username, "octocat")
        self.assertEqual(identity.profile_url, "https://github.com/octocat")

    @patch("operations.github_access.GitHubAccessManager._gh_path", return_value=None)
    @patch("subprocess.run")
    def test_git_remote_fallback_when_no_gh(self, mock_run, mock_gh_path):
        """When gh is absent, extract username from git remote origin."""
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="https://github.com/devuser/my-project.git\n",
            stderr="",
        )

        identity = GitHubIdentityResolver.resolve(force_refresh=True)
        self.assertFalse(identity.cli_installed)
        self.assertEqual(identity.username, "devuser")
        self.assertEqual(identity.profile_url, "https://github.com/devuser")

    @patch("platform.system", return_value="Windows")
    def test_install_command_windows(self, _):
        """Windows install command uses winget."""
        cmd = get_github_install_command()
        self.assertIn("winget install --id GitHub.cli", cmd)

    @patch("operations.github_access.GitHubIdentityResolver.resolve")
    def test_smart_open_dynamic_profile(self, mock_resolve):
        """SmartOpenEngine resolves 'open my github profile' dynamically."""
        mock_resolve.return_value = GitHubIdentity(
            username="alice",
            profile_url="https://github.com/alice",
            display_name="Alice Developer",
            authenticated=True,
            cli_installed=True,
        )

        engine = SmartOpenEngine()
        result = engine.try_resolve("open my github profile")
        self.assertIsNotNone(result)
        self.assertEqual(result.target_type, "url")
        self.assertIn("alice", result.command)

    @patch("operations.github_access.GitHubIdentityResolver.resolve")
    def test_smart_open_dynamic_repos_with_cli(self, mock_resolve):
        """When gh is authenticated, 'open my github repos' yields gh repo list."""
        mock_resolve.return_value = GitHubIdentity(
            username="bob",
            profile_url="https://github.com/bob",
            display_name="Bob",
            authenticated=True,
            cli_installed=True,
        )

        engine = SmartOpenEngine()
        result = engine.try_resolve("open my github repos")
        self.assertIsNotNone(result)
        self.assertEqual(result.command, "gh repo list --limit 15")

    @patch("operations.github_access.GitHubIdentityResolver.resolve")
    def test_translator_dynamic_profile_pattern(self, mock_resolve):
        """Translator resolves 'show mine github profile' via dynamic patterns."""
        mock_resolve.return_value = GitHubIdentity(
            username="charlie",
            profile_url="https://github.com/charlie",
            display_name="Charlie",
            authenticated=True,
            cli_installed=True,
        )

        llm = MagicMock()
        context = MagicMock()
        history = MagicMock()
        context.get_context_summary.return_value = "os=Windows"
        history.search_commands.return_value = []
        history.get_recent.return_value = []

        translator = Translator(llm, context, history)
        result = translator.translate("show mine github profile")
        self.assertEqual(result.source, "local")
        self.assertIn("charlie", result.command)
        # LLM should not have been called because local pattern matched
        llm.generate.assert_not_called()

    @patch("operations.github_access.GitHubIdentityResolver.resolve")
    def test_translator_dynamic_repos_pattern(self, mock_resolve):
        """Translator resolves 'show github repos' to gh repo list."""
        mock_resolve.return_value = GitHubIdentity(
            username="dave",
            profile_url="https://github.com/dave",
            display_name="Dave",
            authenticated=True,
            cli_installed=True,
        )

        llm = MagicMock()
        context = MagicMock()
        history = MagicMock()
        context.get_context_summary.return_value = "os=Windows"
        history.search_commands.return_value = []
        history.get_recent.return_value = []

        translator = Translator(llm, context, history)
        result = translator.translate("show github repos")
        self.assertEqual(result.source, "local")
        self.assertEqual(result.command, "gh repo list --limit 15")
        llm.generate.assert_not_called()

    @patch("operations.github_access.GitHubAccessManager._gh_path", return_value="C:\\Program Files\\GitHub CLI\\gh.exe")
    @patch("subprocess.run")
    def test_identity_dynamically_discovers_organizations(self, mock_run, _):
        """GitHubIdentityResolver populates organizations from gh api user/orgs with zero hardcoding."""
        user_data = {"login": "alice", "name": "Alice", "html_url": "https://github.com/alice"}
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="gh version 2.67.0 (2025-01-01)\n", stderr=""),
            MagicMock(returncode=0, stdout=json.dumps(user_data), stderr=""),
            MagicMock(returncode=0, stdout="Acme-Org\nOpen-Tools\n", stderr=""),
        ]
        identity = GitHubIdentityResolver.resolve(force_refresh=True)
        self.assertEqual(identity.organizations, ["Acme-Org", "Open-Tools"])
        self.assertEqual(GitHubIdentityResolver.resolve_owner("acme", identity), "Acme-Org")
        self.assertEqual(GitHubIdentityResolver.resolve_owner("open tools", identity), "Open-Tools")
        self.assertEqual(GitHubIdentityResolver.resolve_owner("torvalds", identity), "torvalds")

    @patch("operations.github_access.GitHubIdentityResolver.resolve")
    def test_multi_org_translator_and_smart_open_resolution(self, mock_resolve):
        """Users belonging to organizations list personal + org repos, org lists, and specific org repos."""
        mock_resolve.return_value = GitHubIdentity(
            username="alice",
            profile_url="https://github.com/alice",
            display_name="Alice",
            authenticated=True,
            cli_installed=True,
            organizations=["Acme-Studios"],
        )
        llm = MagicMock()
        context = MagicMock()
        history = MagicMock()
        context.get_context_summary.return_value = "os=Windows"
        context.config = MagicMock(default_shell="powershell")
        history.search_commands.return_value = []
        history.get_recent.return_value = []
        translator = Translator(llm, context, history)

        all_res = translator.translate("show my all github repos")
        self.assertEqual(all_res.source, "local")
        self.assertIn("operations.github_access", all_res.command)
        self.assertIn("repos", all_res.command)

        orgs_res = translator.translate("show my github orgs")
        self.assertEqual(orgs_res.source, "local")
        self.assertIn("operations.github_access", orgs_res.command)
        self.assertIn("orgs", orgs_res.command)

        org_only_res = translator.translate("show my org repos")
        self.assertEqual(org_only_res.source, "local")
        self.assertIn("--orgs", org_only_res.command)

        specific_res = translator.translate("show acme repos")
        self.assertEqual(specific_res.source, "local")
        self.assertEqual(specific_res.command, "gh repo list Acme-Studios --limit 30")

        so = SmartOpenEngine(shell="powershell")
        open_all = so.try_resolve("open my all github repos")
        self.assertIsNotNone(open_all)
        self.assertIn("operations.github_access", open_all.command)
        open_org = so.try_resolve("open acme github")
        self.assertIsNotNone(open_org)
        self.assertIn("https://github.com/Acme-Studios", open_org.command)

    def test_repo_list_all_and_bare_readme_across_user_and_orgs(self):
        """repo_list_all aggregates user + orgs cleanly and resolve_repo_across_accounts finds org repos."""
        from pathlib import Path
        from operations.github_access import GitHubAccessManager

        mgr = GitHubAccessManager(Path("."))
        with patch.object(GitHubIdentityResolver, "resolve", return_value=GitHubIdentity(
            username="alice",
            authenticated=True,
            cli_installed=True,
            organizations=["Acme-Org"],
        )), patch.object(mgr, "_run_gh") as run_gh:
            run_gh.side_effect = [
                # user/repos REST call returns 1 personal repo + 1 org repo
                MagicMock(returncode=0, stdout=json.dumps([
                    {"nameWithOwner": "alice/personal-app", "owner": "alice", "ownerType": "User", "isPrivate": True, "isFork": False, "updatedAt": "2026-12-05T00:00:00Z", "description": "", "primaryLanguage": {"name": "Python"}, "url": ""},
                    {"nameWithOwner": "Acme-Org/core-engine", "owner": "Acme-Org", "ownerType": "Organization", "isPrivate": False, "isFork": False, "updatedAt": "2026-12-04T00:00:00Z", "description": "", "primaryLanguage": {"name": "Rust"}, "url": ""},
                ]), stderr=""),
                # bare repo lookup tries alice/core-engine -> 404, then Acme-Org/core-engine -> 200
                MagicMock(returncode=1, stdout="", stderr="not found"),
                MagicMock(returncode=0, stdout=json.dumps({"nameWithOwner": "Acme-Org/core-engine"}), stderr=""),
            ]
            repos = mgr.repo_list_all(limit=50)
            names = [r["nameWithOwner"] for r in repos]
            self.assertEqual(names, ["alice/personal-app", "Acme-Org/core-engine"])

            resolved = mgr.resolve_repo_across_accounts("core-engine")
            self.assertEqual(resolved, "Acme-Org/core-engine")

    def test_bare_readme_and_org_profile_nl_resolution_without_hardcoding(self) -> None:
        from types import SimpleNamespace
        from intelligence.translator import Translator

        ctx = SimpleNamespace(
            config=SimpleNamespace(default_shell="powershell", prefer_local=True, ai_backend="local"),
            working_directory=None,
        )
        t = Translator(None, ctx, None)

        fake_identity = GitHubIdentity(
            cli_installed=True,
            cli_path="gh",
            authenticated=True,
            username="alice",
            profile_url="https://github.com/alice",
            organizations=["Acme-Studios"],
        )
        with patch("operations.github_access.GitHubIdentityResolver.resolve", return_value=fake_identity):
            # Bare README request (not grounded on screen) must delegate to cross-account lookup
            readme_bare = t.translate("read readme of core-engine")
            self.assertIn("operations.github_access", readme_bare.command)
            self.assertIn("readme", readme_bare.command)
            self.assertIn("core-engine", readme_bare.command)

            # Prefix org open (`open acme github`) dynamically resolves Acme-Studios without hardcoding
            org_open = t.translate("open acme github")
            self.assertIn("https://github.com/Acme-Studios", org_open.command)

            # Personal profile open (`open my github`) resolves alice's profile_url rather than /my
            my_open = t.translate("open my github")
            self.assertIn("https://github.com/alice", my_open.command)


if __name__ == "__main__":
    unittest.main()
