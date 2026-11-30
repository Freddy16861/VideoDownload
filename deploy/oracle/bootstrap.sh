#!/usr/bin/env bash
# Explicit first-install operation. Do not run until DNS/deployment are approved.
set -euo pipefail
domain=${1:?Usage: bootstrap.sh domain branch}
branch=${2:?Specify the pushed deployment branch}
case "$domain" in *[!a-z0-9.-]*|'') echo 'Invalid domain' >&2; exit 1;; esac
case "$branch" in -*|*..*|*[!a-zA-Z0-9._/-]*|'') echo 'Invalid branch' >&2; exit 1;; esac
test "$(id -un)" = ubuntu || { echo 'Run as ubuntu' >&2; exit 1; }
node -e 'if(Number(process.versions.node.split(".")[0])<22)process.exit(1)' || { echo 'Install Node.js 22+ first' >&2; exit 1; }
root=/home/ubuntu/freddeazy
source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
test ! -e "$root/config.json" || { echo 'Already bootstrapped; use update-server.bat' >&2; exit 1; }
test -f "$root/shared/github-readonly" || { echo 'Provision the repository-specific read-only deploy key at shared/github-readonly first' >&2; exit 1; }
test -f "$root/shared/github-known-hosts" || { echo 'Provision independently verified GitHub SSH host keys first' >&2; exit 1; }
chmod 600 "$root/shared/github-readonly" "$root/shared/github-known-hosts"
sudo apt-get update
sudo apt-get install -y python3-venv ffmpeg git nginx certbot python3-certbot-nginx
mkdir -p "$root"/{bin,releases,logs,shared/data} "$HOME/.config/systemd/user"
chmod 700 "$root/shared" "$root/shared/data"
git clone -c "core.sshCommand=ssh -i $root/shared/github-readonly -o IdentitiesOnly=yes -o UserKnownHostsFile=$root/shared/github-known-hosts -o StrictHostKeyChecking=yes" --branch "$branch" --single-branch git@github.com:Freddy16861/VideoDownload.git "$root/repo"
cp "$source_dir/updater.py" "$root/bin/updater.py"
cp "$source_dir/freddeazy.service" "$HOME/.config/systemd/user/freddeazy.service"
cp "$source_dir/server.env.example" "$root/shared/server.env"
python3 - "$root" "$domain" "$branch" <<'PY'
import json,secrets,sys
from pathlib import Path
root=Path(sys.argv[1])
env=root/'shared/server.env'
env.write_text(env.read_text().replace('REPLACE_WITH_RANDOM_ADMIN_KEY',secrets.token_hex(32)))
env.chmod(0o600)
(root/'config.json').write_text(json.dumps({'url':'https://'+sys.argv[2], 'branch':sys.argv[3]},indent=2)+'\n')
PY
# Install browser OS dependencies before a sandboxed, unprivileged release starts.
python3 -m venv "$root/setup-venv"
"$root/setup-venv/bin/python" -m pip install -r "$root/repo/requirements.txt"
sudo "$root/setup-venv/bin/python" -m playwright install-deps chromium
# Existing sites remain in place. Certbot obtains a certificate via the existing Nginx.
sudo certbot certonly --nginx -d "$domain"
sed "s/DOWNLOAD_DOMAIN/$domain/g" "$source_dir/nginx.conf.example" | sudo tee /etc/nginx/sites-available/freddeazy >/dev/null
sudo ln -s /etc/nginx/sites-available/freddeazy /etc/nginx/sites-enabled/freddeazy
sudo nginx -t
sudo systemctl reload nginx
systemctl --user daemon-reload
systemctl --user enable freddeazy.service
sudo loginctl enable-linger ubuntu
echo 'Bootstrap ready. Use the local update-server.bat to deploy the first release.'
