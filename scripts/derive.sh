#!/bin/bash
# A finished paramtrack run's derived outputs (as results/runs/RUNS.md's full runs have them), in the run directory:
# - matrices/: pmtool/evidence_matrix.py per module (sent, with --extra-info, and --received), messages/param_receive.py;
# - argmatch_stats/: stats/argmatch/argmatch_stats.py, comparing the run with --compare's runs, if any (with matrices/' --extra-info counts);
# - paths/: comptool/message_paths.py, stats/messages/{path_stats,sample_paths (--influence),stream_edges}.py;
# - unmatched/: stats/messages/unmatched_messages.py.
# Each script's log is next to its outputs (<name>.log or .err); a failed one is reported and the rest still run.
#
# Usage: scripts/derive.sh <run> [--compare <earlier run>]... [--skip argmatch_stats|matrices|paths|unmatched]...
# e.g. scripts/derive.sh results/runs/2026-11-30-all6-caps --compare results/runs/2026-11-29-all6-flags
# Reads the runs' compressed matches.csv/label_keys.csv (.zst) as well (common.open_text).
set -u
[ $# -ge 1 ] || { echo "usage: $0 <run> [--compare <run>]... [--skip <part>]..." >&2; exit 2; }
P=$(cd "$(dirname "$0")/.." && pwd)  # (this checkout)
R=$(realpath --relative-to=$P "$1"); shift  # (relative to the repo, as the outputs name it)
compare=() skip=" "
while [ $# -gt 0 ]; do
  case $1 in
    --compare) compare+=(--run "$(realpath --relative-to=$P "$2")"); shift 2;;
    --skip) skip+="$2 "; shift 2;;
    *) echo "unknown argument $1" >&2; exit 2;;
  esac
done
cd $P
UV=(uv run --with pandas --with networkx --with tabulate --with matplotlib --with pyyaml --with numpy python)
fail=0
run() { local log=$1; shift; timeout 14400 "$@" > $log 2>&1 || { echo "FAILED ($?): $* (log $log)"; fail=1; }; }
out() { local o=$1 e=$2; shift 2; timeout 3600 "$@" > $o 2> $e || { echo "FAILED ($?): $* (log $e)"; fail=1; }; }
want() { [[ $skip != *" $1 "* ]] && mkdir -p $R/$1; }
if want matrices; then
  for d in $R/*/5-matches; do
    m=$(basename $(dirname $d)); [ $m = testbed ] && continue
    run $R/matrices/$m.log "${UV[@]}" pmtool/evidence_matrix.py --run $R/$m --out $R/matrices/$m-evidence-matrix \
      --extra-info
    run $R/matrices/$m-received.log "${UV[@]}" pmtool/evidence_matrix.py --run $R/$m \
      --out $R/matrices/$m-evidence-matrix --received
    run $R/matrices/$m-param_receive.log "${UV[@]}" messages/param_receive.py --module-dir $R/$m \
      --out $R/matrices/param_receive
  done
fi
# (after matrices/: argmatch_stats reads its --extra-info files)
if want argmatch_stats; then
  run $R/argmatch_stats/run.log "${UV[@]}" stats/argmatch/argmatch_stats.py --run $R "${compare[@]}" \
    --out $R/argmatch_stats/argmatch_stats
fi
if want paths; then
  out $R/paths/message_paths.txt $R/paths/message_paths.err "${UV[@]}" comptool/message_paths.py --run $R
  run $R/paths/path_stats.err "${UV[@]}" stats/messages/path_stats.py --run $R --out $R/paths/path_stats
  run $R/paths/sample_paths.err "${UV[@]}" stats/messages/sample_paths.py --run $R --out $R/paths/sample_paths.txt \
    --influence $R/paths/path_influence.txt
  out $R/paths/stream_edges.md $R/paths/stream_edges.err "${UV[@]}" stats/messages/stream_edges.py --run $R
fi
if want unmatched; then
  run $R/unmatched/run.log python3 stats/messages/unmatched_messages.py --run $R --out $R/unmatched
fi
echo "derive.sh done, fail=$fail"
exit $fail
