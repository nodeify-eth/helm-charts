from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
STORE_KEYS = (
    'common-merged-blocks-store-url',
    'common-one-block-store-url',
    'common-forked-blocks-store-url',
)


def render(chart, extra_args=None):
    command = ['helm', 'template', 'fixture', str(ROOT / 'charts' / chart)]
    if extra_args:
        command.extend(extra_args)
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return [document for document in yaml.safe_load_all(result.stdout) if document]


def config_flags(documents, name):
    for document in documents:
        if document.get('kind') != 'ConfigMap':
            continue
        if document.get('metadata', {}).get('name') != name:
            continue
        payload = document.get('data', {}).get('config.yaml')
        if payload is None:
            continue
        parsed = yaml.safe_load(payload)
        return parsed['start']['flags']
    raise AssertionError(f'missing ConfigMap {name}')


class FirehoseStoreUrlTest(unittest.TestCase):
    def assert_default_flags(self, flags, live_addr=None):
        for key in STORE_KEYS:
            self.assertNotIn(key, flags, f'{key} must stay unset so Firehose keeps data-dir defaults')
        if live_addr is None:
            self.assertNotIn('common-live-blocks-addr', flags)
        else:
            self.assertEqual(flags.get('common-live-blocks-addr'), live_addr)

    def test_firehose_core_defaults_omit_empty_store_urls(self):
        documents = render('firehose-core')
        self.assert_default_flags(config_flags(documents, 'fixture-firehose-merger-config'))
        self.assert_default_flags(config_flags(documents, 'fixture-firehose-reader-config'))
        self.assert_default_flags(
            config_flags(documents, 'fixture-firehose-grpc-config'),
            live_addr='fixture-firehose-relayer-svc:10014',
        )

    def test_firehose_ethereum_defaults_omit_empty_store_urls(self):
        documents = render('firehose-ethereum')
        self.assert_default_flags(config_flags(documents, 'fixture-firehose-merger-config'))
        self.assert_default_flags(config_flags(documents, 'fixture-firehose-reader-config'))
        self.assert_default_flags(
            config_flags(documents, 'fixture-firehose-grpc-config'),
            live_addr='fixture-firehose-relayer-svc:10014',
        )

    def test_explicit_store_urls_are_preserved(self):
        documents = render(
            'firehose-core',
            [
                '--set', 'commonConfig.common-merged-blocks-store-url=s3://bucket/merged',
                '--set', 'commonConfig.common-one-block-store-url=s3://bucket/one',
                '--set', 'commonConfig.common-forked-blocks-store-url=s3://bucket/forked',
                '--set', 'commonConfig.common-live-blocks-addr=relayer.example:10014',
            ],
        )
        flags = config_flags(documents, 'fixture-firehose-grpc-config')
        self.assertEqual(flags['common-merged-blocks-store-url'], 's3://bucket/merged')
        self.assertEqual(flags['common-one-block-store-url'], 's3://bucket/one')
        self.assertEqual(flags['common-forked-blocks-store-url'], 's3://bucket/forked')
        self.assertEqual(flags['common-live-blocks-addr'], 'relayer.example:10014')


if __name__ == '__main__':
    unittest.main()
