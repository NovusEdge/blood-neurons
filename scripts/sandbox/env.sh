# Sourced by the other sandbox scripts, from the root of a checkout.
set -a
. "$HOME/.secrets/daytona.env"
set +a
PATH="$HOME/.local/bin:$PATH"
name="${NX_SANDBOX:-nx-dev}"
# Checkouts sharing a sandbox need separate directories, so a worktree does not default to /work/repo.
case "$PWD" in
  */worktrees/*) dir="${NX_WORKDIR:-/work/wt/${PWD##*/worktrees/}}" ;;
  *) dir="${NX_WORKDIR:-/work/repo}" ;;
esac
# sync.sh deletes files under $dir and passes it to a shell unquoted.
case "$dir" in
  *[!A-Za-z0-9_./-]* | *..* | */ | /work/.*) dir= ;;
  /work/?*) ;;
  *) dir= ;;
esac
if [ -z "$dir" ]; then
  echo "NX_WORKDIR must be a plain path below /work, got '${NX_WORKDIR:-$PWD}'" >&2
  exit 1
fi
venv="$dir-venv"
