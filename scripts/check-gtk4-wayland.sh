#!/usr/bin/env bash
# CI only: an isolated native Wayland session, never the user's desktop.
set -euo pipefail
[[ $# == 3 ]] || { echo 'Usage: check-gtk4-wayland.sh PACKAGE NEW_REPORT_DIRECTORY TEST_SEAT' >&2; exit 2; }
package=$(realpath "$1")
reports=$(realpath -m "$2")
test_seat=$(realpath "$3")
: "${XDG_RUNTIME_DIR:?A private runtime directory is required}"
config=$(mktemp)
sway_log=$(mktemp)
sway_pid=''
pointer_pid=''
cleanup() {
    if [[ -n $pointer_pid ]]; then
        kill "$pointer_pid" 2>/dev/null || true
        wait "$pointer_pid" 2>/dev/null || true
    fi
    if [[ -n $sway_pid ]]; then
        kill "$sway_pid" 2>/dev/null || true
        wait "$sway_pid" 2>/dev/null || true
    fi
    mkdir -p "$reports"
    cp "$sway_log" "$reports/compositor.log"
    rm -f "$config" "$sway_log"
}
trap cleanup EXIT
cat > "$config" <<'CONF'
output HEADLESS-1 mode 1280x900
seat seat0 fallback true
default_border none
focus_follows_mouse no
for_window [app_id="org.centaur.Gtk4EmbeddingTest"] floating enable, border none
for_window [app_id="org.centaur.Gtk4"] floating enable, border none
for_window [app_id="org.centaur.ComposerFixture"] floating enable, border none, move position 620 180
CONF
unset DISPLAY WAYLAND_DISPLAY SWAYSOCK
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
sway --unsupported-gpu -c "$config" > "$sway_log" 2>&1 &
sway_pid=$!
shopt -s nullglob
for _ in {1..100}; do
    ipc_sockets=("$XDG_RUNTIME_DIR"/sway-ipc.*.sock)
    for candidate in "$XDG_RUNTIME_DIR"/wayland-*; do
        if [[ -S $candidate ]]; then export WAYLAND_DISPLAY=${candidate##*/}; break; fi
    done
    if [[ ${#ipc_sockets[@]} -gt 0 && -n ${WAYLAND_DISPLAY:-} ]]; then
        export SWAYSOCK=${ipc_sockets[0]}
        break
    fi
    kill -0 "$sway_pid" 2>/dev/null || { cat "$sway_log" >&2; exit 1; }
    sleep 0.1
done
: "${SWAYSOCK:?The disposable compositor did not start}"
# Keep physical-like input devices and one fixed keymap throughout the test.
export CENTAUR_GTK4_TEST_SEAT="$XDG_RUNTIME_DIR/centaur-test-seat.sock"
"$test_seat" "$CENTAUR_GTK4_TEST_SEAT" >> "$sway_log" 2>&1 &
pointer_pid=$!
input_deadline=$((SECONDS + 15))
inputs=''
while (( SECONDS < input_deadline )); do
    # The socket can appear before Sway is answering IPC requests.
    if inputs=$(swaymsg -t get_inputs -r 2>/dev/null) &&
        [[ $inputs == *keyboard* && $inputs == *pointer* ]]; then break; fi
    kill -0 "$sway_pid" 2>/dev/null || { cat "$sway_log" >&2; exit 1; }
    kill -0 "$pointer_pid" 2>/dev/null || { cat "$sway_log" >&2; exit 1; }
    sleep 0.1
done
[[ $inputs == *keyboard* && $inputs == *pointer* ]] || { echo 'Test input devices were not attached.' >&2; exit 1; }
export GDK_BACKEND=wayland CENTAUR_GTK4_TEST_BACKEND=wayland CENTAUR_GTK4_TEST_UNDECORATED=1
if [[ ${CENTAUR_GTK4_UPDATER:-0} == 1 ]]; then
    "$package/bin/centaur-gtk4-updater-check" "$CENTAUR_UPDATER_PREVIOUS" "$CENTAUR_UPDATER_MANIFEST" "$reports/updater"
elif [[ ${CENTAUR_GTK4_PRODUCT:-0} == 1 ]]; then
    "$package/bin/centaur-gtk4-integration-check" --agent-setup "$reports/agent-setup"
    "$package/bin/centaur-gtk4-check" "$reports/embedding"
    if [[ -d result-prompt-baseline ]]; then
        for coordinator in result-prompt-baseline "$package"; do
            label=candidate
            [[ $coordinator != result-prompt-baseline ]] || label=baseline
            python3 scripts/benchmark-prompt-workflows.py --bin-dir "$coordinator/bin" \
                --runner "$package/bin/centaur-gtk4-preview" | tee "$reports/prompt-$label.jsonl"
        done
    fi
    if [[ ${CENTAUR_CHECK_SIGNED_TRANSFER:-0} == 1 ]]; then
        "$package/bin/centaur-gtk4-updater-check" --signed-transfer "$reports/signed-transfer" "$CENTAUR_TRANSFER_MANIFEST"
    fi
    "$package/bin/centaur-gtk4-integration-check" "$reports/integration"
elif [[ ${CENTAUR_GTK4_PRODUCT_ONLY:-0} == 1 ]]; then
    "$package/bin/centaur-gtk4-integration-check" "$reports/integration"
else
    "$package/bin/centaur-gtk4-check" "$reports"
fi
