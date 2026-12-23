# Source from Git Bash: . scripts/env.sh
# Keeps every download, cache and tool install under D:\cgb-data (nothing global, nothing in the repo).
export CGB=D:/cgb-data
export CGB_TOOLS=$CGB/tools
export UV_CACHE_DIR=$CGB/cache/uv
export UV_PYTHON_INSTALL_DIR=$CGB_TOOLS/python
export npm_config_cache=$CGB/cache/npm
export npm_config_update_notifier=false
export HF_HOME=$CGB/cache/huggingface
export PYTHONUTF8=1
# Heavy/optional network features some tools switch on by default.
export DO_NOT_TRACK=1

# Give one tool its own home folder, so it can't touch the real user profile
# (several tools write into ~/.claude, ~/.cursor, %APPDATA% and so on).
tool_home() {
  local h=$CGB/home/$1
  mkdir -p "$h/AppData/Roaming" "$h/AppData/Local"
  export HOME=$h USERPROFILE=$(cygpath -w "$h")
  export APPDATA="$USERPROFILE\\AppData\\Roaming" LOCALAPPDATA="$USERPROFILE\\AppData\\Local"
}
