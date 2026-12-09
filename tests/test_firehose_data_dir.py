from pathlib import Path
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = "/app/firehose-data"


class FirehoseDataDirTest(unittest.TestCase):
    def test_reader_chain_data_uses_the_persistent_mount(self):
        for chart in ("firehose-core", "firehose-ethereum"):
            with self.subTest(chart=chart, mode="full"):
                docs = self.render(
                    chart,
                    "--set-string",
                    "fullMode.jwt.existingSecret=external-jwt",
                )
                reader = next(
                    doc
                    for doc in docs
                    if doc["kind"] == "ConfigMap"
                    and doc["metadata"]["name"] == "data-dir-firehose-reader-config"
                )
                flags = yaml.safe_load(reader["data"]["config.yaml"])["start"]["flags"]
                self.assertEqual(flags["data-dir"], DATA_DIR)
                self.assertIn("--datadir={node-data-dir}", flags["reader-node-arguments"])
                stateful = next(
                    doc
                    for doc in docs
                    if doc["kind"] == "StatefulSet"
                    and doc["metadata"]["name"] == "data-dir-firehose-reader"
                )
                mounts = stateful["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]
                self.assertIn(
                    {"name": "storage", "mountPath": DATA_DIR},
                    mounts,
                )

    def test_chunk_poller_cursor_uses_the_persistent_mount(self):
        for chart in ("firehose-core", "firehose-ethereum"):
            with self.subTest(chart=chart, mode="poller"):
                docs = self.render(
                    chart,
                    "--set",
                    "mode=chunk",
                    "--set",
                    "chunkMode.method=poller",
                    "--set",
                    "chunkMode.chunkConfig.workers=1",
                    "--set",
                    "chunkMode.chunkConfig.stopBlock=100",
                )
                config = next(doc for doc in docs if doc["kind"] == "ConfigMap")
                rendered = yaml.safe_load(config["data"]["chunk-0.yaml"])
                flags = rendered["start"]["flags"]
                self.assertEqual(flags["data-dir"], DATA_DIR)
                self.assertIn(f"--data-dir={DATA_DIR}", flags["reader-node-arguments"])
                self.assertNotIn("--data-dir=/data", flags["reader-node-arguments"])
                stateful = next(doc for doc in docs if doc["kind"] == "StatefulSet")
                mounts = stateful["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]
                self.assertIn(
                    {"name": "storage", "mountPath": DATA_DIR},
                    mounts,
                )

    def render(self, chart, *args):
        result = subprocess.run(
            ["helm", "template", "data-dir", str(ROOT / "charts" / chart), *args],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


if __name__ == "__main__":
    unittest.main()
