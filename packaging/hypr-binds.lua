-- >>> voice-keyboard (managed by voice-keyboard/install.sh; edits between the markers are overwritten)
do
    local vk = os.getenv("HOME") .. "/.local/bin/vk"
    local st = { ptt = false, cancelled = false, toggle = false }
    -- Push-to-talk key as an xkb keycode, so it works in every keyboard layout.
    -- 108 = Right Alt. Change it with: PTT_KEYCODE=<code> ./install.sh
    local PTT = @PTT@
    local ESC = 9

    -- Hold to talk. non_consuming keeps the key working in shortcuts.
    hl.bind("code:" .. PTT, function()
        st.ptt, st.cancelled = true, false
        hl.exec_cmd(vk .. " start")
    end, { non_consuming = true, ignore_mods = true, description = "Voice keyboard: push to talk" })

    hl.bind("code:" .. PTT, function()
        if st.ptt and not st.cancelled then hl.exec_cmd(vk .. " stop") end
        st.ptt = false
    end, { release = true, non_consuming = true, ignore_mods = true, description = "Voice keyboard: finish" })

    -- Some sessions never start graphical-session.target, so start the daemon from here.
    hl.on("hyprland.start", function()
        hl.exec_cmd("systemctl --user import-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE"
            .. " && { systemctl --user is-active -q graphical-session.target"
            .. " || systemctl --user restart voice-keyboard; }")
    end)

    -- Hands-free: Super+Shift+D starts, pressing it again finishes, Escape cancels.
    hl.bind("SUPER + SHIFT + D", function()
        st.toggle = not st.toggle
        hl.exec_cmd(vk .. " toggle")
    end, { description = "Voice keyboard: hands-free toggle" })

    -- Event arguments: xkb keycode, time (ms), state (1 = pressed, 0 = released).
    -- Another key pressed while the talk key is held means a shortcut, not dictation.
    hl.on("input.keyboard.key", function(code, _, state)
        if not (st.ptt or st.toggle) or state ~= 1 or code == PTT then return end
        if st.ptt then
            st.ptt, st.cancelled = false, true
            hl.exec_cmd(vk .. " cancel")
        elseif code == ESC then
            st.toggle = false
            hl.exec_cmd(vk .. " cancel")
        end
    end)
end
-- <<< voice-keyboard
