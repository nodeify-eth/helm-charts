import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_URL = 'https://offline.invalid/snapshot.tar.lz4'


class CosmosSnapshotSkipTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.home = self.work / 'home'
        self.data = self.home / 'data'
        self.data.mkdir(parents=True)
        self.flag = self.home / '.snapshot_downloaded'
        self.calls = self.work / 'curl-calls'
        bin_dir = self.work / 'bin'
        bin_dir.mkdir()
        timeout = bin_dir / 'timeout'
        timeout.write_text('#!/bin/sh\nshift\nexec "$@"\n')
        timeout.chmod(0o755)
        curl = bin_dir / 'curl'
        curl.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CURL_CALLS"\nexit 1\n')
        curl.chmod(0o755)
        self.env = {**os.environ,
                    'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
                    'CHAIN_HOME': str(self.home),
                    'CURL_CALLS': str(self.calls),
                    'SNAPSHOT_ENABLED': 'true',
                    'SNAPSHOT_SOURCE': 'direct:' + SNAPSHOT_URL,
                    'SNAPSHOT_TIMEOUT': '1'}

    def run_snapshot(self):
        command = ['helm', 'template', 'snapshot-test', str(ROOT / 'charts/cosmos-node'),
                   '--show-only', 'templates/configmap.yaml']
        script = yaml.safe_load(subprocess.check_output(command, text=True))['data']['init.sh']
        marker = 'main "$@"'
        self.assertTrue(script.rstrip().endswith(marker))
        self.assertEqual(script.count(marker), 1)
        definitions, tail = script.rsplit(marker, 1)
        self.assertFalse(tail.strip())
        script = definitions + 'download_snapshot\n'
        return subprocess.run(['sh', '-c', script], env=self.env, text=True,
                              capture_output=True, timeout=10)

    def assert_attempted(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(SNAPSHOT_URL, self.calls.read_text())
        self.assertFalse(self.flag.exists())
        self.assertIn('Failed to download snapshot', result.stdout)

    def assert_skipped(self, result, reason):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.calls.exists())
        self.assertFalse(self.flag.exists())
        self.assertIn(reason, result.stdout)

    def test_validator_state_alone_retries_snapshot(self):
        (self.data / 'priv_validator_state.json').write_text('{}\n')
        self.assert_attempted(self.run_snapshot())

    def test_empty_data_dir_retries_snapshot(self):
        self.assert_attempted(self.run_snapshot())

    def test_blockstore_directory_skips_without_writing_flag(self):
        (self.data / 'blockstore.db').mkdir()
        (self.data / 'priv_validator_state.json').write_text('{}\n')
        self.assert_skipped(self.run_snapshot(), 'Chain data already present')

    def test_application_db_file_skips_without_writing_flag(self):
        (self.data / 'application.db').write_text('db')
        self.assert_skipped(self.run_snapshot(), 'Chain data already present')

    def test_completed_flag_skips_without_downloading(self):
        self.flag.write_text('Snapshot downloaded and extracted successfully\n')
        result = self.run_snapshot()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.calls.exists())
        self.assertIn('Snapshot already downloaded', result.stdout)
        self.assertEqual(self.flag.read_text(), 'Snapshot downloaded and extracted successfully\n')


if __name__ == '__main__':
    unittest.main()
