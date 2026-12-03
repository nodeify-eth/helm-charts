import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
HASH = "A" * 64
PRIOR = textwrap.dedent(
    """\
    [statesync]
    enable = false
    rpc_servers = ""
    trust_height = 0
    trust_hash = ""

    [fastsync]
    version = "v0"
    """
)


class CosmosStateSyncTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.config = self.work / "home/config"
        self.config.mkdir(parents=True)
        self.config_file = self.config / "config.toml"
        self.config_file.write_text(PRIOR)
        bin_dir = self.work / "bin"
        bin_dir.mkdir()
        curl = bin_dir / "curl"
        curl.write_text(
            "#!/bin/sh\n"
            "set -eu\n"
            'url=""\n'
            'for arg in "$@"; do url=$arg; done\n'
            'case "$url" in\n'
            "  *height=*)\n"
            '    cat "$CURL_HASH_BODY"\n'
            "    ;;\n"
            "  *)\n"
            '    cat "$CURL_HEIGHT_BODY"\n'
            "    ;;\n"
            "esac\n"
        )
        curl.chmod(0o755)
        self.height_body = self.work / "height.json"
        self.hash_body = self.work / "hash.json"
        self.env = {
            **os.environ,
            "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
            "CHAIN_HOME": str(self.work / "home"),
            "STATE_SYNC_ENABLED": "true",
            "STATE_SYNC_RPC": "https://rpc.example",
            "STATE_SYNC_HEIGHT_OFFSET": "2000",
            "CURL_HEIGHT_BODY": str(self.height_body),
            "CURL_HASH_BODY": str(self.hash_body),
        }

    def run_state_sync(self):
        rendered = subprocess.check_output(
            [
                "helm",
                "template",
                "state-sync",
                str(ROOT / "charts/cosmos-node"),
                "--show-only",
                "templates/configmap.yaml",
            ],
            text=True,
        )
        script = yaml.safe_load(rendered)["data"]["init.sh"]
        marker = 'main "$@"'
        self.assertTrue(script.rstrip().endswith(marker))
        definitions, tail = script.rsplit(marker, 1)
        self.assertFalse(tail.strip())
        script = definitions + "configure_state_sync\n"
        return subprocess.run(
            ["sh", "-c", script],
            env=self.env,
            text=True,
            capture_output=True,
            timeout=10,
        )

    def test_error_hash_does_not_enable_state_sync(self):
        self.height_body.write_text(
            '{"result":{"block":{"header":{"height":"25000000"}}}}\n'
        )
        self.hash_body.write_text(
            '{"jsonrpc":"2.0","error":{"code":-32000,"message":"height not available"}}\n'
        )
        result = self.run_state_sync()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Failed to get trust hash", result.stdout)
        self.assertNotIn("configured successfully", result.stdout)
        self.assertEqual(self.config_file.read_text(), PRIOR)
        self.assertFalse((self.config / "config.toml.bak").exists())

    def test_null_height_fails_before_rewriting_config(self):
        self.height_body.write_text('{"error":"rate limit"}\n')
        self.hash_body.write_text("{}\n")
        result = self.run_state_sync()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Failed to get latest height", result.stdout)
        self.assertNotIn("Illegal number", result.stderr)
        self.assertEqual(self.config_file.read_text(), PRIOR)

    def test_chain_shorter_than_offset_keeps_config(self):
        self.height_body.write_text(
            '{"result":{"block":{"header":{"height":"100"}}}}\n'
        )
        self.hash_body.write_text("{}\n")
        result = self.run_state_sync()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not positive", result.stdout)
        self.assertEqual(self.config_file.read_text(), PRIOR)

    def test_numeric_height_and_hex_hash_are_written(self):
        self.height_body.write_text(
            '{"result":{"block":{"header":{"height":"25000000"}}}}\n'
        )
        self.hash_body.write_text(
            '{"result":{"block_id":{"hash":"%s"}}}\n' % HASH
        )
        result = self.run_state_sync()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("configured successfully", result.stdout)
        written = self.config_file.read_text()
        self.assertIn("enable = true", written)
        self.assertIn('rpc_servers = "https://rpc.example"', written)
        self.assertIn("trust_height = 24998000", written)
        self.assertIn('trust_hash = "%s"' % HASH, written)
        self.assertIn('version = "v0"', written)


if __name__ == "__main__":
    unittest.main()
