from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
CHARTS = ('firehose-core', 'firehose-ethereum')


class FirehoseStorageClassTest(unittest.TestCase):
    def render(self, chart, *settings):
        result = subprocess.run(
            ['helm', 'template', 'storage-check', str(ROOT / 'charts' / chart),
             '--set', 'fullMode.jwt.existingSecret=fixture-jwt', *settings],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return [document for document in yaml.safe_load_all(result.stdout) if document]

    def claims(self, documents):
        claims = []
        for document in documents:
            if document.get('kind') != 'StatefulSet':
                continue
            claims.extend(document.get('spec', {}).get('volumeClaimTemplates') or [])
        self.assertTrue(claims, 'expected StatefulSet volume claims')
        return claims

    def test_default_claims_omit_storage_class_so_the_cluster_default_applies(self):
        for chart in CHARTS:
            with self.subTest(chart=chart, mode='full'):
                claims = self.claims(self.render(chart))
                for claim in claims:
                    self.assertNotIn(
                        'storageClassName',
                        claim['spec'],
                        'empty storageClass must omit storageClassName; '
                        'an empty string disables the default StorageClass',
                    )
            with self.subTest(chart=chart, mode='chunk-firehose'):
                claims = self.claims(self.render(chart, '--set', 'mode=chunk'))
                for claim in claims:
                    self.assertNotIn('storageClassName', claim['spec'])
            with self.subTest(chart=chart, mode='chunk-poller'):
                claims = self.claims(self.render(
                    chart, '--set', 'mode=chunk', '--set', 'chunkMode.method=poller',
                ))
                for claim in claims:
                    self.assertNotIn('storageClassName', claim['spec'])

    def test_explicit_storage_class_is_written_on_every_claim(self):
        for chart in CHARTS:
            with self.subTest(chart=chart, mode='full'):
                claims = self.claims(self.render(
                    chart, '--set', 'fullMode.storage.storageClass=fast-ssd',
                ))
                for claim in claims:
                    self.assertEqual(claim['spec']['storageClassName'], 'fast-ssd')
            with self.subTest(chart=chart, mode='chunk-firehose'):
                claims = self.claims(self.render(
                    chart, '--set', 'mode=chunk',
                    '--set', 'chunkMode.storage.storageClass=fast-ssd',
                ))
                for claim in claims:
                    self.assertEqual(claim['spec']['storageClassName'], 'fast-ssd')
            with self.subTest(chart=chart, mode='chunk-poller'):
                claims = self.claims(self.render(
                    chart, '--set', 'mode=chunk', '--set', 'chunkMode.method=poller',
                    '--set', 'chunkMode.storage.storageClass=fast-ssd',
                ))
                for claim in claims:
                    self.assertEqual(claim['spec']['storageClassName'], 'fast-ssd')


if __name__ == '__main__':
    unittest.main()
