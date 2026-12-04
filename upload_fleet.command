#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "Checking the NAC/EMY fleet roster and aircraft images..."
.venv/bin/python3 upload_fleet.py

fleet_tmp=$(mktemp -d /tmp/fos-fleet-upload-XXXXXX)
trap 'rm -rf "$fleet_tmp"' EXIT

echo "Preparing a clean fleet release..."
git archive HEAD | tar -x -C "$fleet_tmp" --exclude='.backups' --exclude='.backups/*'
cp server.py loadplan.py loadplan_engine.py pbs_parser.py schedule_source.py release_schedule.py fleet_catalog.py MASTERLOG.py MASTERLOG_FOS.py fos_pages.py release_engine.py simbrief_ofp.py \
  pairing_edit.py pairing_engine.py turn_times.py aim_cg.py loadplan_payload.py tps_layout.py pdf_text_layout.py network_search.py aircraft_exchange.py security.py masterlog_core.py MASTERLOG_JetPlan.py MASTERLOG_Hawaiian.py SPEEDOTHER.py fleet_thrust_tables.py toliss_a32f_thrust_tables.py write_tps_section.py \
  a32f_speed_policy.py a32f_speed_tables.json atis_runways.py notam_validity.py intersection_performance.py thrust_fallback.py \
  requirements.txt railway.json Procfile README.md CHANGELOG.md .release-version upload_fleet.py upload_fleet.command "$fleet_tmp"/
mkdir -p "$fleet_tmp/scripts"
cp scripts/check_deploy_bundle.py "$fleet_tmp/scripts/"
mkdir -p "$fleet_tmp/assets/fonts"
cp "NAC SMART ROUTES.xlsx" "$fleet_tmp/NAC SMART ROUTES.xlsx"
cp assets/fonts/CourierNew-Regular.ttf "$fleet_tmp/assets/fonts/"
mkdir -p "$fleet_tmp/static"
cp static/overview.css static/network.js static/station_clocks.js static/csrf.js "$fleet_tmp/static/"
mkdir -p "$fleet_tmp/data/FLEET IMAGES"
cp data/'FLEET IMAGES'/*.png data/'FLEET IMAGES'/'NAC FLEET - full.csv' "$fleet_tmp/data/FLEET IMAGES"/

echo "Checking the complete deployment bundle before uploading..."
.venv/bin/python3 scripts/check_deploy_bundle.py "$fleet_tmp"

echo "Publishing the fleet release..."
(
  cd "$fleet_tmp"
  railway up \
    --project 90f9cca9-e284-45ef-a2f9-d798ab1daae1 \
    --environment 34b808d1-f380-41f8-8fe2-30061d837a7d \
    --service 3cede2b6-ecc8-44ea-b3c8-f9438bd1096e \
    --ci \
    --message "Publish NAC/EMY fleet roster and artwork"
)

echo "Waiting for the live site..."
for attempt in $(seq 1 30); do
  if curl --fail --silent --show-error https://mobilefos-production.up.railway.app/health >/dev/null; then
    echo "Fleet release is live."
    read -r -p "Press Return to close..." _
    exit 0
  fi
  sleep 5
done

echo "The deployment started, but the health check did not finish in time."
read -r -p "Press Return to close..." _
exit 1
