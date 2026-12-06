#!/bin/bash
# A finished paramtrack run's derived outputs (as results/runs/RUNS.md's full runs have them), in the run directory:
# - matrices/: pmtool/evidence_matrix.py per module (sent, with --extra-info, and --received), messages/param_receive.py;
# - argmatch_stats/: stats/argmatch/argmatch_stats.py, comparing the run with --compare's runs, if any (with matrices/' --extra-info counts);
# - paths/: comptool/message_paths.py (--influence), stats/messages/{path_stats,sample_paths (--influence),stream_edges,path_ends (--influence)}.py,
#   all from one build of the graph (stats/messages/paths_outputs.py);
# - unmatched/: stats/messages/unmatched_messages.py;
# - matrices/refined/: the final refined param-send matrix per module, combining the run's repeated refinematches runs
#   (refine_matches/<module>-r<n>, <module>-baseline-r<n>) by the policy in
#   .claude/skills/refinematches/scripts/combine_runs.py (its combined answers: refine_matches/combined/<module>/).
# paths/ and unmatched/ get the testbed's --api-ids and --external files (testbeds/prombench/{api_ids,external}.txt).
# Each script's log is next to its outputs (<name>.log or .err); a failed one is reported and the rest still run.
#
# Usage: scripts/derive.sh <run> [--compare <earlier run>]... [--skip argmatch_stats|matrices|paths|unmatched|refined]...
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
TB=(--api-ids testbeds/prombench/api_ids.txt --external testbeds/prombench/external.txt)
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
  run $R/paths/paths_outputs.err "${UV[@]}" stats/messages/paths_outputs.py --run $R "${TB[@]}" --dir $R/paths
fi
# (after matrices/: the refined matrices start from its pages)
if [[ $skip != *" refined "* ]] && ls -d $R/refine_matches/*-r[0-9]* > /dev/null 2>&1; then
  mkdir -p $R/matrices/refined
  run $R/matrices/refined/combine_runs.log "${UV[@]}" .claude/skills/refinematches/scripts/combine_runs.py $R
fi
if want unmatched; then
  run $R/unmatched/run.log python3 stats/messages/unmatched_messages.py --run $R "${TB[@]}" --out $R/unmatched
fi
echo "derive.sh done, fail=$fail"
exit $fail
