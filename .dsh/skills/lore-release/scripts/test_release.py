"""Exercise the release commands without Git, credentials or network writes."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

import release


class ReleaseSafetyTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.notes = "| 安装包大小 | 1,000 字节 |\n| SHA-256 | `" + "A" * 64 + "` |"
        (root / "v1.0.0.md").write_text(self.notes, encoding="utf-8")
        installer = root / "Lore-Setup.exe"
        installer.touch()
        self.asset = {"name": installer.name, "size": 1000, "digest": "sha256:" + "a" * 64, "id": 1}
        self.published = {"id": 7, "name": "Lore v1.0.0", "body": self.notes,
                          "draft": False, "assets": [self.asset]}
        for name, value in {"ROOT": root, "NOTES_DIR": root, "INSTALLER": installer}.items():
            self.mock(name, value)
        self.mock("github_token").return_value = "fixture"
        self.mock("local_manifest").return_value = {"installer_exists": True, "installer_bytes": 1000,
                                                    "installer_mib": 0.001, "installer_sha256": "A" * 64}
        self.mock("git_capture").side_effect = lambda args, **kw: self.notes if args[0] == "show" else "head"
        self.remote = self.mock("remote_tag_commit")
        self.remote.return_value = "head"
        self.run_command = self.mock("run")
        self.run_command.return_value.stdout = "v1.0.0"
        self.api = self.mock("api")
        self.api.return_value = (200, self.published)

    def mock(self, name, *args):
        patcher = patch.object(release, name, *args)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def invoke(self, *args):
        with redirect_stdout(StringIO()):
            return release.main(list(args))

    def tag_conflict(self):
        self.remote.return_value = "old"
        release.git_capture.side_effect = lambda args, **kw: {
            "status": "", "rev-parse": "head" if args[-1] == "HEAD" else "old", "ls-remote": "head"
        }[args[0]]

    def test_tag_conflict_checked_before_any_git_write(self):
        self.tag_conflict()
        for status in (200, 503):
            self.api.side_effect = [(200, {"object": {"sha": "raw"}}), (status, self.published)]
            with self.assertRaises(SystemExit):
                self.invoke("tag", "1.0.0", "--move")
            self.assertTrue(all(c.args[0][0] == "node" for c in self.run_command.call_args_list))

    def test_unpublished_move_leases_tag_object(self):
        self.tag_conflict()
        self.remote.side_effect = ["old", "head"]
        self.api.side_effect = [(200, {"object": {"sha": "raw"}}), (404, None)]
        self.assertEqual(self.invoke("tag", "1.0.0", "--move"), 0)
        self.assertIn("--force-with-lease=refs/tags/v1.0.0:raw", self.run_command.call_args.args[0])

    def test_manifest_requires_matching_size_and_hash(self):
        self.assertEqual(self.invoke("manifest", "1.0.0"), 0)
        for bad in ("", self.notes.replace("1,000", "900"), self.notes + "\n" + self.notes):
            (release.NOTES_DIR / "v1.0.0.md").write_text(bad, encoding="utf-8")
            self.assertEqual(self.invoke("manifest", "1.0.0"), 1)

    def test_published_asset_and_notes_are_immutable(self):
        self.assertEqual(self.invoke("publish", "1.0.0"), 0)
        for field, value in (("digest", None), ("digest", "sha256:wrong"), ("size", 1)):
            with patch.dict(self.asset, {field: value}), self.assertRaises(SystemExit):
                self.invoke("publish", "1.0.0", "--replace-asset")
        self.published["body"] = "different"
        with self.assertRaises(SystemExit):
            self.invoke("publish", "1.0.0")
        self.assertTrue(all(c.args[0] == "GET" for c in self.api.call_args_list))

    def test_local_notes_cannot_override_tag(self):
        release.git_capture.side_effect = lambda args, **kw: "other" if args[0] == "show" else "head"
        with self.assertRaises(SystemExit):
            self.invoke("publish", "1.0.0")
        self.api.assert_not_called()

    def test_verify_without_installer_uses_release_notes(self):
        release.local_manifest.return_value = {"installer_exists": False}
        runs = {"workflow_runs": [{"head_branch": "v1.0.0", "head_sha": "head",
                                   "status": "completed", "conclusion": "success"}]}
        self.api.side_effect = lambda method, url, *a, **kw: (200, runs if "/actions/" in url else self.published)
        self.assertEqual(self.invoke("verify", "1.0.0"), 0)
        for field, value in (("size", 1), ("digest", None), ("digest", "sha256:wrong")):
            with patch.dict(self.asset, {field: value}):
                self.assertEqual(self.invoke("verify", "1.0.0"), 1)


if __name__ == "__main__":
    main()
