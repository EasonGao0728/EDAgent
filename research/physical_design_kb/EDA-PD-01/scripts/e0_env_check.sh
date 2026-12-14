set -u
echo "== date"; date -Iseconds
echo "== identity"; id -u; hostname
echo "== disk_avail_gb"; df -BG --output=avail /home | tail -1
echo "== df_h"; df -h /home | tail -1
mkdir -p ~/pd01/inputs ~/pd01/profile ~/pd01/matrix ~/pd01/roundtrip ~/pd01/tmp
echo "== pd01_usage"; du -sh ~/pd01
SR=/home/lxq_intern/ibench-demo/main-agent-remote-v1
echo "== deployment_manifest"; sha256sum "$SR/deployment-manifest.json"; stat -c '%s %y' "$SR/deployment-manifest.json"
echo "== own_eda_procs"
PIDS=$(pgrep -u lxq_intern -f 'iEDA|innovus' || true)
if [ -n "$PIDS" ]; then
  ps -o pid,ppid,lstart,etime,pcpu,pmem,args -p $(echo "$PIDS" | tr '\n' ',' | sed 's/,$//')
else
  echo "none"
fi
echo "== load"; uptime
