from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts" / "firehose-core"
READER_IMAGE = "ghcr.io/streamingfast/go-ethereum:geth-v1.16.9-fh3.0"
POLLER_IMAGE = "ghcr.io/streamingfast/firehose-ethereum:v2.25.0"
CORE_IMAGE = "ghcr.io/streamingfast/firehose-core:v1.21.2"


class FirehoseCoreImageTest(unittest.TestCase):
    def test_reader_runs_fireeth_from_the_image_that_contains_geth(self):
        docs = self.render(
            "--set-string",
            "fullMode.jwt.existingSecret=external-jwt",
        )
        reader = self.workload(docs, "StatefulSet", "image-firehose-reader")
        container = reader["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(container["image"], READER_IMAGE)
        self.assertEqual(container["command"], ["fireeth"])
        merger = self.workload(docs, "Deployment", "image-firehose-merger")
        merger_container = merger["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(merger_container["image"], CORE_IMAGE)
        self.assertNotIn("command", merger_container)

    def test_poller_runs_fireeth_from_the_ethereum_image(self):
        docs = self.render(
            "--set",
            "mode=chunk",
            "--set",
            "chunkMode.method=poller",
            "--set",
            "chunkMode.chunkConfig.workers=1",
            "--set",
            "chunkMode.chunkConfig.stopBlock=100",
        )
        poller = self.workload(docs, "StatefulSet", "firehose-poller-chunk-0")
        container = poller["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(container["image"], POLLER_IMAGE)
        self.assertEqual(container["command"], ["fireeth"])
        config = next(doc for doc in docs if doc["kind"] == "ConfigMap")
        flags = yaml.safe_load(config["data"]["chunk-0.yaml"])["start"]["flags"]
        self.assertEqual(flags["reader-node-path"], "fireeth")

    def render(self, *args):
        result = subprocess.run(
            ["helm", "template", "image", str(CHART), *args],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return [doc for doc in yaml.safe_load_all(result.stdout) if doc]

    def workload(self, docs, kind, name):
        return next(
            doc
            for doc in docs
            if doc["kind"] == kind and doc["metadata"]["name"] == name
        )


if __name__ == "__main__":
    unittest.main()
