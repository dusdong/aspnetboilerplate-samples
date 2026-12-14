"""本地接口只接受与 Samples 拓扑、框架清单和复用集合一致的输入。"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from samples_validation.servicing import BASE, ENTRIES, FRAMEWORK, HOST, REUSE, topology, validate_topology


class LocalInputs(unittest.TestCase):
    def setUp(self):
        version = "10.6.0-preview.1.servicing.1"
        self.config = {"mode": "local-servicing", "samplesCommit": BASE, "version": version,
                       "mappingSha256": "a" * 64, "frameworkCommit": "b" * 40,
                       "roles": {role: topology(role) for role in ENTRIES}}
        self.overlay = {"commit": BASE}
        self.batch = {
            "version": version, "mode": "local-servicing", "batch": version, "publicRelease": False,
            "source": {"commit": "b" * 40, "mappingSha256": "a" * 64},
            "mapping": {"sha256": "a" * 64, "version": version},
            "roles": {role: topology(role)["packages"] for role in ENTRIES},
            "packages": {n: {"version": version, "dependencies": {}} for n in set(FRAMEWORK) - REUSE | HOST},
            "reuse": {n: {"version": FRAMEWORK[n], "dependencies": {}} for n in REUSE},
        }
        validate_topology(self.config, self.batch, self.overlay)

    def reject(self, message):
        with self.assertRaisesRegex(RuntimeError, message):
            validate_topology(self.config, self.batch, self.overlay)

    def test_old_topology(self):
        self.config["roles"]["simple-host"]["pins"].pop("SimpleTaskSystem.Web.Core")
        self.reject("本地拓扑")

    def test_source_mismatch(self):
        self.overlay["commit"] = "d" * 40
        self.reject("基线")

    def test_role_mismatch(self):
        self.batch["roles"]["db05-probe"] = self.batch["roles"]["simple-host"]
        self.reject("子集")

    def test_mixed_package(self):
        self.batch["packages"]["Du.Abp"]["version"] = "10.5.4"
        self.reject("混批")

    def test_missing_reuse(self):
        self.batch["reuse"].pop("Du.AutoMapper")
        self.reject("复用")

    def test_range_is_not_exact(self):
        self.batch["packages"]["Du.Abp.AutoMapper"]["dependencies"]["Du.AutoMapper"] = "14.0.1"
        self.reject("精确边")

    def test_wrong_mapping(self):
        self.batch["mapping"]["sha256"] = "0" * 64
        self.reject("映射")
