import hashlib
import io
import json
import tarfile
import unittest
from unittest.mock import patch

import verify_release as release


VERSION = "1.2.3-rc.1"
MANIFEST = {
    "name": "@vertaaux/mcp-server",
    "version": VERSION,
    "repository": {"url": "git+https://github.com/VertaaUX/mcp-server.git"},
    "bin": {"vertaaux-mcp": "dist/index.js"},
}


def tarball(manifest=MANIFEST, files=("package/package.json", "package/dist/index.js")):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name in files:
            payload = json.dumps(manifest).encode() if name.endswith(".json") else b"fixture"
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return out.getvalue()


class VerifyRelease(unittest.TestCase):
    def setUp(self):
        self.data = tarball()
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.rule = {"name": "main", "type": "branch"}
        self.policy = {"custom_branch_policies": True, "protected_branches": False}
        self.rules = {"total_count": 1, "branch_policies": [self.rule]}
        self.asset = {
            "id": 8, "state": "uploaded", "size": len(self.data),
            "name": f"vertaaux-mcp-server-{VERSION}.tgz", "digest": "sha256:" + self.digest,
        }
        self.draft = {"id": 7, "draft": True, "tag_name": "v" + VERSION, "assets": [self.asset]}
        self.metadata = {
            "environments/npm-publish": {"deployment_branch_policy": self.policy},
            "environments/npm-publish/deployment-branch-policies": self.rules,
            "releases/7": self.draft,
        }

    def fetch(self, path, *, binary=False):
        if binary:
            self.assertEqual(path, "releases/assets/8")
            return self.data
        return self.metadata[path]

    def check(self):
        with patch.object(release, "api", self.fetch):
            release.verify_release("7", VERSION, self.digest)

    def test_reviewed_draft(self):
        self.check()

    def test_invalid_inputs_stop_before_access(self):
        with patch.object(release, "api") as api:
            for args in [("../", VERSION, self.digest), ("7", "01.2.3", self.digest),
                         ("7", "1.2.3-01", self.digest), ("7", VERSION, "abc")]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    release.verify_release(*args)
            api.assert_not_called()

    def test_protection_and_release_metadata(self):
        for target, updates in [
            (self.policy, {"custom_branch_policies": False}),
            (self.rules, {"total_count": 2}),
            (self.rule, {"name": "*"}),
            (self.rule, {"type": "tag"}),
            (self.draft, {"draft": False}),
            (self.draft, {"tag_name": "v0.0.0"}),
            (self.draft, {"assets": [self.asset, self.asset]}),
            (self.asset, {"state": "starter"}),
            (self.asset, {"size": 0}),
            (self.asset, {"digest": "sha256:" + "0" * 64}),
        ]:
            with self.subTest(updates=updates), patch.dict(target, updates), self.assertRaises(ValueError):
                self.check()

    def test_actual_download_must_match_review(self):
        self.data = bytes(len(self.data))
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.check()

    def test_archive_identity(self):
        for changes in [{"name": "other"}, {"version": "0.0.0"}, {"bin": {}},
                        {"repository": {}}, {"publishConfig": {"tag": "latest"}}]:
            data = tarball({**MANIFEST, **changes})
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                release.verify_archive(data, VERSION, hashlib.sha256(data).hexdigest())

    def test_missing_or_ambiguous_files(self):
        for files in [("package/package.json",), ("package/dist/index.js",),
                      ("package/package.json", "package/package.json", "package/dist/index.js")]:
            data = tarball(files=files)
            with self.subTest(files=files), self.assertRaises(ValueError):
                release.verify_archive(data, VERSION, hashlib.sha256(data).hexdigest())
