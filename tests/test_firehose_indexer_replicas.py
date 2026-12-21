from pathlib import Path
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class FirehoseIndexerReplicasTest(unittest.TestCase):
    def deployments(self, chart, *sets):
        result = subprocess.run(
            ['helm', 'template', 'replica-check', str(ROOT / 'charts' / chart),
             '--set-string', 'fullMode.jwt.existingSecret=external-jwt',
             *sets],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, 'render failed; output suppressed')
        docs = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
        found = {}
        for doc in docs:
            if doc.get('kind') != 'Deployment':
                continue
            name = doc['metadata']['name']
            if name.endswith('-indexer') or name.endswith('-relayer'):
                found[name.rsplit('-', 1)[-1]] = doc['spec']['replicas']
        return found

    def test_indexer_replicas_follow_indexer_values(self):
        for chart in ('firehose-core', 'firehose-ethereum'):
            with self.subTest(chart=chart):
                replicas = self.deployments(
                    chart,
                    '--set', 'fullMode.components.relayer.replicas=3',
                    '--set', 'fullMode.components.indexer.replicas=1')
                self.assertEqual(replicas.get('relayer'), 3)
                self.assertEqual(replicas.get('indexer'), 1)

                scaled = self.deployments(
                    chart,
                    '--set', 'fullMode.components.relayer.replicas=1',
                    '--set', 'fullMode.components.indexer.replicas=2')
                self.assertEqual(scaled.get('relayer'), 1)
                self.assertEqual(scaled.get('indexer'), 2)
