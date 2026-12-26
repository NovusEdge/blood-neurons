# Sourced by the other sandbox scripts, from the root of a checkout.
set -a
. "$HOME/.secrets/daytona.env"
set +a
PATH="$HOME/.local/bin:$PATH"
name="${NX_SANDBOX:-nx-dev}"
# One sandbox serves every checkout, so parallel worktrees need their own directory.
case "$PWD" in
  */worktrees/*) dir="/work/wt/${PWD##*/worktrees/}" ;;
  *) dir=/work/repo ;;
esac
