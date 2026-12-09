#!/usr/bin/env bash
# Stress test for KJS Leads on this server, in a SEPARATE temporary copy with its own database and fake data.
# The real Leads (project kjs-leads) and its data are not touched. Run from this folder:
#
#   nohup bash stress.sh > /root/kjs-leads-stress.log 2>&1 &     then:  tail -f /root/kjs-leads-stress.log
#
# Settings (optional):  LEADS=20000  SECONDS_PER_TEST=30  MAIN_URL=https://kjsindia.com/
set -euo pipefail
cd "$(dirname "$0")"

LEADS=${LEADS:-20000}
SECONDS_PER_TEST=${SECONDS_PER_TEST:-30}
MAIN_URL=${MAIN_URL:-https://kjsindia.com/}     # the main kjsindia.com website, to see if it slows down
REAL_LEADS_URL=${REAL_LEADS_URL:-http://127.0.0.1:8082/}
OUT=/root/kjs-leads-stress-$(date +%Y%m%d-%H%M)
DC="docker compose -f docker-compose.stress.yml"
mkdir -p "$OUT"

avail_mb=$(free -m | awk '/^Mem:/ {print $7}')
if [ "$avail_mb" -lt 1500 ]; then
  echo "Only ${avail_mb} MB memory available; need at least 1500 MB. Not starting." >&2
  exit 1
fi

# Fresh throwaway credentials for the stress copy only (never printed).
export STRESS_TOKEN=$(openssl rand -hex 16) STRESS_SECRET=$(openssl rand -hex 32)

echo "== Starting the stress copy (own database, same limits as the real Leads)"
$DC up -d --build db backend
for i in $(seq 1 60); do
  if $DC exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" 2>/dev/null; then
    echo "   ready"; break
  fi
  sleep 2
  [ "$i" = 60 ] && { echo "stress copy did not start" >&2; exit 1; }
done

monitor() {  # every 5 s: response time of the main website and the real Leads, plus memory and container CPU
  echo "time,main_site_ms,main_site_code,real_leads_ms,real_leads_code,mem_available_mb" > "$OUT/monitor.csv"
  while true; do
    m=$(curl -s -o /dev/null -m 10 -w "%{time_total},%{http_code}" "$MAIN_URL" || true); m=${m:-10,000}
    l=$(curl -s -o /dev/null -m 10 -w "%{time_total},%{http_code}" "$REAL_LEADS_URL" || true); l=${l:-10,000}
    mem=$(free -m | awk '/^Mem:/ {print $7}')
    echo "$(date +%T),$(echo "$m" | awk -F, '{printf "%.0f,%s", $1*1000, $2}'),$(echo "$l" | awk -F, '{printf "%.0f,%s", $1*1000, $2}'),$mem" >> "$OUT/monitor.csv"
    docker stats --no-stream --format "{{.Name}} {{.CPUPerc}} {{.MemUsage}}" >> "$OUT/docker-stats.txt" 2>/dev/null
    sleep 5
  done
}
monitor &
MON=$!
trap 'kill $MON 2>/dev/null || true' EXIT

echo "== 60 s baseline: main website before any load"
sleep 60
BASE_LINES=$(($(wc -l < "$OUT/monitor.csv") - 1))

echo "== Stress test: $LEADS coffee leads (Agglomerated + Spray-Dried Instant Coffee) across ~90 countries"
$DC run --rm -e PYTHONUNBUFFERED=1 loadgen sh -c "pip install -q httpx==0.28.1 && python run_stress.py \
    --url http://backend:8000 --token $STRESS_TOKEN --secret $STRESS_SECRET \
    --leads $LEADS --seconds $SECONDS_PER_TEST --products coffee --global-countries" | tee "$OUT/results.txt"

kill $MON 2>/dev/null || true
echo
echo "== Main website (kjsindia.com) during the test"
awk -F, -v base="$BASE_LINES" 'NR>1 {
    ms=$2; code=$3; if (NR-1 <= base) {b[++nb]=ms} else {d[++nd]=ms; if (code!=200) bad++}
  }
  function med(a, n,   i,j,t) { for(i=1;i<=n;i++) for(j=i+1;j<=n;j++) if (a[j]<a[i]) {t=a[i];a[i]=a[j];a[j]=t}; return n? a[int((n+1)/2)] : 0 }
  function mx(a, n,   i,m) { m=0; for(i=1;i<=n;i++) if (a[i]>m) m=a[i]; return m }
  END { printf "   before: median %d ms, worst %d ms\n   during: median %d ms, worst %d ms, non-200 answers: %d of %d\n",
        med(b,nb), mx(b,nb), med(d,nd), mx(d,nd), bad+0, nd }' "$OUT/monitor.csv" | tee -a "$OUT/results.txt"
awk -F, 'NR>1 && ($6<min || min=="") {min=$6} END {print "   lowest free memory during the test: " min " MB"}' "$OUT/monitor.csv" | tee -a "$OUT/results.txt"
echo
echo "Results saved in $OUT  (results.txt, monitor.csv, docker-stats.txt)"
echo "The stress copy is still running with its 20k fake leads. Remove it with:"
echo "   cd $(pwd) && docker compose -f docker-compose.stress.yml down -v"
