# The ssh of a night-flow agent's git (its GIT_SSH_COMMAND): git may fetch over SSH, say a git
# dependency, but never push, whatever the URL. NIGHT_FLOW_SSH is the owner's own ssh command.
for word in "$@"; do
  case $word in
  *receive-pack*)
    echo "night-flow: agents don't push; night-flow pushes your commits after your run" >&2
    exit 1
    ;;
  esac
done
ssh=${NIGHT_FLOW_SSH:-$(git config --get core.sshCommand || echo ssh)}
eval "exec $ssh \"\$@\""
