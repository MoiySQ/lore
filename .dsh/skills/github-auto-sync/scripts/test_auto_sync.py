"""Offline tests for GitHub transport selection and verification."""
import os
import subprocess
import unittest
import urllib.request
from unittest.mock import patch

import auto_sync


class ProxyTests(unittest.TestCase):
    def setUp(self):
        for name, value in (("getproxies_registry", {"https": "http://127.0.0.1:1234"}),
                            ("proxy_bypass_registry", False)):
            mock = patch.object(urllib.request, name, return_value=value, create=True)
            mock.start()
            self.addCleanup(mock.stop)

    def test_github_only_and_parent_environment_unchanged(self):
        with patch.dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="user.name",
                        GIT_CONFIG_VALUE_0="fixture", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull):
            env = auto_sync.network_env()
            self.assertEqual(os.environ["GIT_CONFIG_COUNT"], "1")
            self.assertEqual(env["GIT_CONFIG_VALUE_0"], "fixture")
            for host, expected in (("github.com", "http://127.0.0.1:1234"), ("example.org", "")):
                result = subprocess.run(["git", "config", "--get-urlmatch", "http.proxy",
                                         f"https://{host}/owner/repo.git"], env=env, cwd=os.path.dirname(__file__),
                                        capture_output=True, text=True)
                self.assertEqual(result.stdout.strip(), expected)

    def test_disabled_or_excluded_uses_existing_configuration(self):
        for proxies, bypass in (({}, False), ({"https": "http://localhost:1234"}, True)):
            urllib.request.getproxies_registry.return_value = proxies
            urllib.request.proxy_bypass_registry.return_value = bypass
            env = auto_sync.network_env()
            self.assertEqual(env.get("GIT_CONFIG_COUNT"), os.environ.get("GIT_CONFIG_COUNT"))
            self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")

    def test_no_local_change_still_checks_remote(self):
        with patch.object(auto_sync, "git", return_value=(0, "local", "")), \
             patch.object(auto_sync, "read_status", return_value=[]), \
             patch.object(auto_sync, "upstream_info", return_value=("origin/main", 0)), \
             patch.object(auto_sync, "remote_branch_sha", return_value=("different", None)) as remote, \
             patch.object(auto_sync, "emit") as emit:
            self.assertEqual(auto_sync.main([]), 2)
            self.assertEqual(emit.call_args.args[0]["status"], "remote_mismatch")
            self.assertEqual(remote.call_args.args[2]["GIT_TERMINAL_PROMPT"], "0")


if __name__ == "__main__":
    unittest.main()
