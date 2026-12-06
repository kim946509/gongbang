#!/bin/sh
# Herdr's service profile is separate from the user's interactive environment.
export HOME="$GONGBANG_USER_HOME"
export SHELL="$GONGBANG_USER_SHELL"
if [ -n "$GONGBANG_USER_XDG" ]; then
    export XDG_CONFIG_HOME="$GONGBANG_USER_XDG"
else
    unset XDG_CONFIG_HOME
fi
unset GONGBANG_USER_HOME GONGBANG_USER_SHELL GONGBANG_USER_XDG
exec "$SHELL" -l "$@"
