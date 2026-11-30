"""Root-owned network setup. Only Freddeazy's isolated namespace is changed."""
import configparser
import ipaddress
import os
from pathlib import Path
import subprocess
import sys
import tempfile

NS = 'freddeazy-vpn'
LINK = 'fdzwg'
DNS = Path('/etc/netns') / NS


def run(*args):
    subprocess.run(args, check=True)


def down():
    if Path('/run/netns', NS).exists():
        if subprocess.check_output(['ip', 'netns', 'pids', NS]).strip():
            raise RuntimeError('Stop the application before removing its VPN network')
        subprocess.run(['ip', '-n', NS, 'link', 'delete', LINK], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        run('ip', 'netns', 'delete', NS)
    if DNS.exists():
        (DNS/'resolv.conf').unlink(missing_ok=True)
        DNS.rmdir()


def up():
    if Path('/run/netns', NS).exists():
        raise RuntimeError('Namespace already exists; inspect it before restarting')
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read('/etc/wireguard/freddeazy.conf')
    addresses = [str(ipaddress.ip_interface(x.strip())) for x in cfg['Interface']['Address'].split(',')]
    servers = [str(ipaddress.ip_address(x.strip())) for x in cfg['Interface']['DNS'].split(',')]
    run('ip', 'netns', 'add', NS)
    try:
        # Its encrypted UDP socket stays in the host namespace, while all new
        # application sockets are in NS and have only a WireGuard default route.
        run('ip', 'link', 'add', LINK, 'type', 'wireguard')
        with tempfile.NamedTemporaryFile(mode='w', prefix='freddeazy-wg-') as out:
            os.chmod(out.name, 0o600)
            out.write('[Interface]\nPrivateKey = '+cfg['Interface']['PrivateKey']+'\n[Peer]\n')
            for key in ('PublicKey', 'PresharedKey', 'Endpoint', 'AllowedIPs'):
                if key in cfg['Peer']:
                    out.write(key+' = '+cfg['Peer'][key]+'\n')
            out.write('PersistentKeepalive = 25\n')
            out.flush()
            run('wg', 'setconf', LINK, out.name)
        run('ip', 'link', 'set', LINK, 'netns', NS)
        for address in addresses:
            run('ip', '-n', NS, 'address', 'add', address, 'dev', LINK)
        run('ip', '-n', NS, 'link', 'set', 'lo', 'up')
        run('ip', '-n', NS, 'link', 'set', LINK, 'mtu', '1280', 'up')
        run('ip', '-n', NS, 'route', 'add', 'default', 'dev', LINK)
        if any(ipaddress.ip_interface(a).version == 6 for a in addresses):
            run('ip', '-n', NS, '-6', 'route', 'add', 'default', 'dev', LINK)
        DNS.mkdir(parents=True, exist_ok=True)
        (DNS/'resolv.conf').write_text(''.join('nameserver '+s+'\n' for s in servers))
        (DNS/'resolv.conf').chmod(0o644)
    except BaseException:
        subprocess.run(['ip', 'link', 'delete', LINK], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        down()
        raise


if __name__ == '__main__':
    if os.geteuid() != 0 or sys.argv[1:] not in (['up'], ['down']):
        raise SystemExit('Run as root with up or down')
    up() if sys.argv[1] == 'up' else down()
