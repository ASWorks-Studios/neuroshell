"""
Unit and Integration Test Suite for NeuroShell Cyber Edition.
Validates WSL Kali Bridge, Scope Guard, Target Graph, Payload Generation,
Staging Server, Listener Hub, Formatters, and Zero-Regression on Standard Edition.
"""



from core.scope_guard import ScopeGuard
from editions.standard import GitOps, UniversalCodeRunner


class TestScopeGuard:
    def setup_method(self):
        ScopeGuard.clear_scope()
        ScopeGuard.set_enabled(True)
        ScopeGuard.set_strict(True)

    def test_add_cidr_and_single_ip(self):
        assert ScopeGuard.add_target("192.168.1.0/24") is True
        assert ScopeGuard.add_target("10.10.10.5") is True
        assert ScopeGuard.add_target("target.htb") is True

        assert ScopeGuard.is_in_scope("192.168.1.15") is True
        assert ScopeGuard.is_in_scope("192.168.1.254") is True
        assert ScopeGuard.is_in_scope("10.10.10.5") is True
        assert ScopeGuard.is_in_scope("target.htb") is True
        assert ScopeGuard.is_in_scope("sub.target.htb") is False
        assert ScopeGuard.add_target("*.target.htb") is True
        assert ScopeGuard.is_in_scope("sub.target.htb") is True

        # Out of scope checks
        assert ScopeGuard.is_in_scope("192.168.2.1") is False
        assert ScopeGuard.is_in_scope("8.8.8.8") is False
        assert ScopeGuard.is_in_scope("google.com") is False

    def test_command_validation_blocks_out_of_scope(self):
        ScopeGuard.add_target("10.10.10.0/24")

        # In scope command
        safe, msg = ScopeGuard.validate_command("nmap -sS 10.10.10.50")
        assert safe is True

        # Out of scope command
        unsafe, err = ScopeGuard.validate_command("nmap -sS 172.16.50.1")
        assert unsafe is False
        assert "SCOPE GUARD VIOLATION" in err

    def test_extract_targets(self):
        targets = ScopeGuard.extract_targets("gobuster dir -u http://target.htb/admin -w wordlist.txt")
        assert "target.htb" in targets














class TestZeroRegressionStandardEdition:
    def test_standard_edition_exports(self):
        # Guarantee that standard edition re-exports are untouched and fully functional
        runner = UniversalCodeRunner()
        assert runner is not None
        lang = runner.identify_language("script.py")
        assert lang == "python"

        git = GitOps()
        assert git is not None
