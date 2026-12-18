#!/bin/sh
# Put src/ on the VM: back up what's there, install, restart the dashboard, compare checksums.
#   HOST=user@address scripts/deploy.sh      (a VM or server that runs Media check under systemd)
# The scanner is read fresh by every job, so it needs no restart. Only the dashboard does.
set -eu
HOST="${HOST:?set HOST=user@address of the machine to deploy to}"
cd "$(dirname "$0")/.."
stamp=$(date +%Y%m%d-%H%M%S)
COPYFILE_DISABLE=1 tar -cf /tmp/media-check-deploy.tar -C src media-check.py web
scp -q /tmp/media-check-deploy.tar "$HOST:/tmp/media-check-deploy.tar"
ssh "$HOST" "set -e
rm -rf /tmp/mc-deploy && mkdir /tmp/mc-deploy && tar -xf /tmp/media-check-deploy.tar -C /tmp/mc-deploy 2>/dev/null
cd /opt/media-check
sudo cp -p media-check.py media-check.py.bak-$stamp
for f in web/*.py; do sudo cp -p \$f \$f.bak-$stamp; done
sudo mkdir -p web.bak-$stamp && sudo cp -p web/static/* web.bak-$stamp/
sudo install -m 755 -o root -g root /tmp/mc-deploy/media-check.py media-check.py
for f in /tmp/mc-deploy/web/*.py; do sudo install -m 644 -o root -g root \$f web/\$(basename \$f); done
sudo install -m 644 -o root -g root /tmp/mc-deploy/web/changelog.json web/changelog.json
for f in /tmp/mc-deploy/web/static/*; do sudo install -m 644 -o root -g root \$f web/static/\$(basename \$f); done
sudo systemctl restart media-web; sleep 3; systemctl is-active media-web"
bad=0
for f in $(cd src && ls media-check.py web/*.py web/changelog.json web/static/*); do
  a=$(md5 -q "src/$f" 2>/dev/null || md5sum "src/$f" | cut -d' ' -f1)
  b=$(ssh "$HOST" "md5sum /opt/media-check/$f" | cut -d' ' -f1)
  [ "$a" = "$b" ] && echo "ok   $f" || { echo "DIFF $f"; bad=1; }
done
exit $bad
