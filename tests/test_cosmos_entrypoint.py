import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
GENESIS = b'{"chain_id":"cosmoshub-4","app_state":{"real":true}}\n'
DEFAULT_GENESIS = b'{"chain_id":"default"}\n'
SEED = 'ade4d8bc8cbe014af6ebdf3cb7b1e9ad36f412c0@seeds.polkachu.com:14956'


def rendered_scripts():
    rendered = subprocess.check_output(
        ['helm', 'template', 'entrypoint-test', str(ROOT / 'charts/cosmos-node'),
         '--show-only', 'templates/configmap.yaml'],
        text=True,
    )
    data = yaml.safe_load(rendered)['data']
    return data['init.sh'], data['entrypoint.sh']


class CosmosEntrypointTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.home = self.work / 'home'
        self.config = self.home / 'config'
        self.config.mkdir(parents=True)
        self.calls = self.work / 'init-calls'
        bin_dir = self.work / 'bin'
        bin_dir.mkdir()
        daemon = bin_dir / 'gaiad'
        daemon.write_text(
            '#!/bin/sh\nset -eu\n'
            'printf "%s\\n" "$*" >> "$INIT_CALLS"\n'
            'home=\n'
            'while [ "$#" -gt 0 ]; do\n'
            '  if [ "$1" = "--home" ]; then home=$2; shift 2; continue; fi\n'
            '  shift\n'
            'done\n'
            'mkdir -p "$home/config"\n'
            'cat > "$home/config/config.toml" <<\'EOF\'\n'
            'proxy_app = "tcp://127.0.0.1:26658"\n'
            'moniker = "validator"\n'
            '\n'
            '[p2p]\n'
            'laddr = "tcp://0.0.0.0:26656"\n'
            'seeds = ""\n'
            'persistent_peers = ""\n'
            '\n'
            '[statesync]\n'
            'enable = false\n'
            'rpc_servers = ""\n'
            'trust_height = 0\n'
            'trust_hash = ""\n'
            '\n'
            '[blocksync]\n'
            'version = "v0"\n'
            '\n'
            '[instrumentation]\n'
            'prometheus = false\n'
            'EOF\n'
            'printf \'%s\' "$DEFAULT_GENESIS" > "$home/config/genesis.json"\n'
            'printf \'{}\' > "$home/config/node_key.json"\n'
        )
        daemon.chmod(0o755)
        self.env = {
            **os.environ,
            'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
            'HOME': str(self.home),
            'CHAIN_ID': 'cosmoshub-4',
            'DAEMON_NAME': 'gaiad',
            'INIT_CALLS': str(self.calls),
            'DEFAULT_GENESIS': DEFAULT_GENESIS.decode(),
        }
        _, self.entrypoint = rendered_scripts()

    def run_entrypoint(self):
        return subprocess.run(
            ['sh', '-c', self.entrypoint, 'entrypoint.sh', 'true'],
            env=self.env, text=True, capture_output=True, timeout=10,
        )

    def test_init_keeps_downloaded_genesis_and_reapplies_bootstrap(self):
        (self.config / 'config.toml').write_text(
            '# chart seed file\n[p2p]\nseeds = "wiped"\n'
        )
        (self.config / 'genesis.json.downloaded').write_bytes(GENESIS)
        (self.home / '.rivot-bootstrap').write_text(
            f'seeds {SEED}\n'
            'statesync_rpc https://cosmos-rpc.polkachu.com:443,https://cosmos-rpc.polkachu.com:443\n'
            'statesync_height 12345\n'
            'statesync_hash ABCDEF\n'
        )
        result = self.run_entrypoint()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.config / 'genesis.json').read_bytes(), GENESIS)
        self.assertFalse((self.config / 'genesis.json.downloaded').exists())
        config = (self.config / 'config.toml').read_text()
        self.assertIn('proxy_app = "tcp://127.0.0.1:26658"', config)
        self.assertIn(f'seeds = "{SEED}"', config)
        self.assertNotIn('seeds = "wiped"', config)
        self.assertIn('enable = true', config)
        self.assertIn(
            'rpc_servers = "https://cosmos-rpc.polkachu.com:443,https://cosmos-rpc.polkachu.com:443"',
            config,
        )
        self.assertIn('trust_height = 12345', config)
        self.assertIn('trust_hash = "ABCDEF"', config)
        self.assertFalse((self.home / '.rivot-bootstrap').exists())
        self.assertIn('--overwrite', self.calls.read_text())

        # A restart must not init again or put the bootstrap seeds back.
        (self.config / 'config.toml').write_text(
            'proxy_app = "tcp://127.0.0.1:26658"\n'
            '[p2p]\nseeds = "edited-by-operator"\n'
            '[statesync]\nenable = false\nrpc_servers = ""\n'
            'trust_height = 0\ntrust_hash = ""\n'
            '[blocksync]\nversion = "v0"\n'
        )
        self.calls.write_text('')
        again = self.run_entrypoint()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.calls.read_text(), '')
        self.assertIn('seeds = "edited-by-operator"', (self.config / 'config.toml').read_text())
        self.assertEqual((self.config / 'genesis.json').read_bytes(), GENESIS)

    def test_full_config_survives_init_while_seeds_are_applied(self):
        (self.config / 'config.toml').write_text(
            'proxy_app = "tcp://127.0.0.1:26658"\n'
            'moniker = "snapshot"\n'
            '[p2p]\nseeds = ""\npersistent_peers = "keep-me@10.0.0.1:26656"\n'
            '[statesync]\nenable = false\nrpc_servers = ""\n'
            'trust_height = 0\ntrust_hash = ""\n'
            '[blocksync]\nversion = "v0"\n'
        )
        (self.config / 'genesis.json').write_bytes(GENESIS)
        (self.home / '.rivot-bootstrap').write_text(f'seeds {SEED}\n')
        result = self.run_entrypoint()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        config = (self.config / 'config.toml').read_text()
        self.assertIn('moniker = "snapshot"', config)
        self.assertIn('persistent_peers = "keep-me@10.0.0.1:26656"', config)
        self.assertIn(f'seeds = "{SEED}"', config)
        self.assertEqual((self.config / 'genesis.json').read_bytes(), GENESIS)

    def test_failed_init_restores_genesis_and_full_config(self):
        daemon = self.work / 'bin' / 'gaiad'
        daemon.write_text(
            '#!/bin/sh\nset -eu\n'
            'printf "%s\\n" "$*" >> "$INIT_CALLS"\n'
            'home=\n'
            'while [ "$#" -gt 0 ]; do\n'
            '  if [ "$1" = "--home" ]; then home=$2; shift 2; continue; fi\n'
            '  shift\n'
            'done\n'
            'printf \'%s\' "$DEFAULT_GENESIS" > "$home/config/genesis.json"\n'
            'printf \'proxy_app = "wiped"\\nseeds = ""\\n\' > "$home/config/config.toml"\n'
            'exit 1\n'
        )
        daemon.chmod(0o755)
        (self.config / 'config.toml').write_text(
            'proxy_app = "tcp://127.0.0.1:26658"\npersistent_peers = "keep-me"\n'
        )
        (self.config / 'genesis.json').write_bytes(GENESIS)
        result = self.run_entrypoint()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.config / 'genesis.json').read_bytes(), GENESIS)
        config = (self.config / 'config.toml').read_text()
        self.assertIn('persistent_peers = "keep-me"', config)
        self.assertNotIn('wiped', config)
        self.assertFalse((self.config / 'config.toml.rivot-keep').exists())
        self.assertFalse((self.config / 'genesis.json.rivot-keep').exists())

    def test_statesync_section_is_added_to_a_seeds_only_config(self):
        init, _ = rendered_scripts()
        marker = 'main "$@"'
        self.assertTrue(init.rstrip().endswith(marker))
        definitions, tail = init.rsplit(marker, 1)
        self.assertFalse(tail.strip())
        script = definitions + 'configure_state_sync\n'
        bin_dir = self.work / 'curlbin'
        bin_dir.mkdir()
        curl = bin_dir / 'curl'
        curl.write_text(
            '#!/bin/sh\nset -eu\n'
            'url=\n'
            'for arg in "$@"; do\n'
            '  case "$arg" in\n'
            '    http*) url=$arg ;;\n'
            '  esac\n'
            'done\n'
            'case "$url" in\n'
            '  *height=*) printf \'{"result":{"block_id":{"hash":"HASHHASH"}}}\' ;;\n'
            '  */block) printf \'{"result":{"block":{"header":{"height":"20000"}}}}\' ;;\n'
            '  *) echo unexpected "$url" >&2; exit 1 ;;\n'
            'esac\n'
        )
        curl.chmod(0o755)
        (self.config / 'config.toml').write_text('[p2p]\nseeds = "only-seeds"\n')
        env = {
            **os.environ,
            'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
            'CHAIN_HOME': str(self.home),
            'STATE_SYNC_ENABLED': 'true',
            'STATE_SYNC_RPC': 'https://cosmos-rpc.example:443',
            'STATE_SYNC_HEIGHT_OFFSET': '2000',
        }
        result = subprocess.run(
            ['sh', '-c', script], env=env, text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        config = (self.config / 'config.toml').read_text()
        self.assertIn('[statesync]', config)
        self.assertIn('enable = true', config)
        self.assertIn('rpc_servers = "https://cosmos-rpc.example:443"', config)
        self.assertIn('trust_height = 18000', config)
        self.assertIn('trust_hash = "HASHHASH"', config)
        self.assertIn('seeds = "only-seeds"', config)
        marker_body = (self.home / '.rivot-statesync').read_text()
        self.assertIn('statesync_rpc https://cosmos-rpc.example:443', marker_body)
        self.assertIn('statesync_height 18000', marker_body)
        self.assertIn('statesync_hash HASHHASH', marker_body)


if __name__ == '__main__':
    unittest.main()
