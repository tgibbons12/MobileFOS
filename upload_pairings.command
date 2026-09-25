#!/bin/bash
# Double-click launcher: deploy the current recovery code and route data,
# then push every bid-pack .txt file into the live Pairing Library.
set -e
cd "$(dirname "$0")"

echo "Deploying MobileCCI code and route data..."
tmpdir=$(mktemp -d /tmp/fos-railway-XXXXXX)
git archive HEAD | tar -x -C "$tmpdir" --exclude='.backups' --exclude='.backups/*'
cp server.py pairing_edit.py pairing_engine.py turn_times.py requirements.txt README.md CHANGELOG.md "$tmpdir"/
mkdir -p "$tmpdir/data"
cp data/route_network.csv "$tmpdir/data/route_network.csv"
test -f "$tmpdir/server.py"
test -f "$tmpdir/requirements.txt"
railway up "$tmpdir" --path-as-root --project 90f9cca9-e284-45ef-a2f9-d798ab1daae1 \
  --service 3cede2b6-ecc8-44ea-b3c8-f9438bd1096e --environment production \
  --ci --message "Deploy before PBS pairing upload"

echo "Waiting for MobileCCI to become healthy..."
healthy=""
for attempt in {1..30}; do
  if curl -fsS --max-time 5 https://mobilefos-production.up.railway.app/health 2>/dev/null \
      | grep -q '"status":"ok"'; then
    healthy=1
    break
  fi
  sleep 2
done
if [ -z "$healthy" ]; then
  echo "Deployment did not become healthy; pairing upload cancelled." >&2
  echo "Check Railway runtime logs before trying again." >&2
  exit 1
fi

echo "Uploading PBS pairing packs..."
.venv/bin/python3 bulk_import_packs.py --url https://mobilefos-production.up.railway.app --username jetcentric
echo
read -p "Done. Press Return to close..."
