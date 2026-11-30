import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
GENESIS = b'{"chain_id":"already-synced","app_state":{}}\n'


class CosmosInitSkipTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.home = self.work / 'home'
        self.config = self.home / 'config'
        self.data = self.home / 'data'
        self.config.mkdir(parents=True)
        self.data.mkdir()
        (self.config / 'config.toml').write_text('proxy_app = "tcp://127.0.0.1:26658"\n')
        (self.config / 'app.toml').write_text('minimum-gas-prices = "0uatom"\n')
        (self.data / 'priv_validator_state.json').write_text(
            '{"height":"10","round":0,"step":0}\n'
        )
        (self.config / 'genesis.json').write_bytes(GENESIS)
        self.calls = self.work / 'wget-calls'
        bin_dir = self.work / 'bin'
        bin_dir.mkdir()
        wget = bin_dir / 'wget'
        wget.write_text(
            '#!/bin/sh\nprintf "download\\n" >> "$WGET_CALLS"\nexit 1\n'
        )
        wget.chmod(0o755)
        apk = bin_dir / 'apk'
        apk.write_text('#!/bin/sh\nprintf "apk\\n" >> "$WGET_CALLS"\nexit 1\n')
        apk.chmod(0o755)
        rendered = subprocess.check_output(
            ['helm', 'template', 'init-skip', str(ROOT / 'charts/cosmos-node'),
             '--show-only', 'templates/configmap.yaml'],
            text=True,
        )
        script = yaml.safe_load(rendered)['data']['init.sh']
        marker = 'main "$@"'
        self.assertTrue(script.rstrip().endswith(marker))
        self.script = script
        self.env = {
            **os.environ,
            'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
            'CHAIN_HOME': str(self.home),
            'CHAIN_NAME': 'cosmoshub',
            'DAEMON_NAME': 'gaiad',
            'GENESIS_URL': 'https://offline.invalid/genesis.json',
            'WGET_CALLS': str(self.calls),
        }

    def run_init(self):
        return subprocess.run(
            ['sh', '-c', self.script],
            env=self.env,
            text=True,
            capture_output=True,
            timeout=10,
        )

    def test_restart_skips_genesis_download_when_chain_data_exists(self):
        result = self.run_init()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('already initialized', result.stdout)
        self.assertFalse(self.calls.exists(), result.stdout + result.stderr)
        self.assertEqual((self.config / 'genesis.json').read_bytes(), GENESIS)
        self.assertFalse((self.config / 'genesis.json.downloaded').exists())

    def test_downloaded_marker_still_counts_as_initialized(self):
        (self.config / 'genesis.json').unlink()
        (self.config / 'genesis.json.downloaded').write_bytes(GENESIS)
        result = self.run_init()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('already initialized', result.stdout)
        self.assertEqual((self.config / 'genesis.json.downloaded').read_bytes(), GENESIS)

    def test_missing_app_config_still_initializes(self):
        (self.config / 'app.toml').unlink()
        result = self.run_init()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('already initialized', result.stdout)
        self.assertIn('apk', self.calls.read_text())


if __name__ == '__main__':
    unittest.main()
