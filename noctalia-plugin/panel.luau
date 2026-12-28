--!nonstrict
-- Noctalia v5 popup panel for rgbd-ctl:
--   - Inline effect-specific colors & parameters right on the main view
--   - Matugen Sync + 4 theme color roles
--   - Devices submenu (toggle & per-device overrides)

local SPECTRUM_SEGMENTS = 20

local MODE_LABELS = {
    static_theme = "Static",
    breathing = "Breathing",
    rainbow = "Rainbow",
    theme_wave = "Wave",
    comet = "Comet",
    sparkle = "Sparkle",
    audio = "Music",
    garland = "Garland",
    fire = "Fire",
}

local state = {
    view = "main", -- "main" | "devices" | "device_detail"
    effectsExpanded = false,
    selectedDeviceId = nil,
    online = false,
    mode = "static_theme",
    availableModes = { "static_theme", "breathing", "rainbow", "theme_wave", "comet", "sparkle", "audio", "garland", "fire" },
    brightness = 80,
    sync = true,
    themeRole = "primary",
    connected = false,
    dryRun = false,
    devices = {},
    palettePrimary = "#89b4fa",
    paletteSecondary = "#cba6f7",
    paletteAccent = "#f5c2e7",
    paletteSource = "fallback",
    matugenColors = {
        primary = "#7152ff",
        secondary = "#7d52ff",
        accent = "#ff5297",
        highlight = "#ff6452",
    },
    customColors = nil,
    effectParams = {},
    hue = 215,
    sat = 100,
    hue2 = 270,
    hue3 = 330,
    devHue = 215,
    devSat = 100,
    devBrightnessDraft = nil,
    noticeText = nil,
    errorText = nil,
}

local function clamp(val, lo, hi)
    if val < lo then
        return lo
    end
    if val > hi then
        return hi
    end
    return val
end

local function hsvToHex(hDeg, sPct, vPct)
    local h = (hDeg % 360) / 60.0
    local s = clamp(sPct, 0, 100) / 100.0
    local v = clamp(vPct, 0, 100) / 100.0
    local c = v * s
    local x = c * (1.0 - math.abs((h % 2.0) - 1.0))
    local m = v - c
    local r, g, b = 0, 0, 0
    if h < 1 then
        r, g, b = c, x, 0
    elseif h < 2 then
        r, g, b = x, c, 0
    elseif h < 3 then
        r, g, b = 0, c, x
    elseif h < 4 then
        r, g, b = 0, x, c
    elseif h < 5 then
        r, g, b = x, 0, c
    else
        r, g, b = c, 0, x
    end
    local ri = math.floor((r + m) * 255 + 0.5)
    local gi = math.floor((g + m) * 255 + 0.5)
    local bi = math.floor((b + m) * 255 + 0.5)
    return string.format("#%02x%02x%02x", ri, gi, bi)
end

local function hexToHsv(hexStr)
    if type(hexStr) ~= "string" then
        return 215, 100
    end
    local clean = string.gsub(hexStr, "^#", "")
    if #clean ~= 6 then
        return 215, 100
    end
    local r = (tonumber(string.sub(clean, 1, 2), 16) or 0) / 255.0
    local g = (tonumber(string.sub(clean, 3, 4), 16) or 0) / 255.0
    local b = (tonumber(string.sub(clean, 5, 6), 16) or 0) / 255.0
    local maxC = math.max(r, g, b)
    local minC = math.min(r, g, b)
    local delta = maxC - minC

    local h = 0
    if delta > 0.0001 then
        if maxC == r then
            h = 60.0 * (((g - b) / delta) % 6.0)
        elseif maxC == g then
            h = 60.0 * (((b - r) / delta) + 2.0)
        else
            h = 60.0 * (((r - g) / delta) + 4.0)
        end
    end
    if h < 0 then
        h = h + 360.0
    end
    local s = (maxC > 0.0001) and (delta / maxC) * 100.0 or 0.0
    return math.floor(h + 0.5), math.floor(s + 0.5)
end

local function getEffectParam(effName, key, defaultVal)
    local tbl = state.effectParams[effName]
    if type(tbl) == "table" and tbl[key] ~= nil then
        return tonumber(tbl[key]) or defaultVal
    end
    return defaultVal
end

local function setLocalEffectParam(effName, key, val)
    if type(state.effectParams[effName]) ~= "table" then
        state.effectParams[effName] = {}
    end
    state.effectParams[effName][key] = val
end

local function findSelectedDevice()
    if not state.selectedDeviceId then
        return nil
    end
    for _, dev in ipairs(state.devices) do
        if dev.id == state.selectedDeviceId then
            return dev
        end
    end
    return nil
end

local render
local refreshStatus

local function runCommand(argv, notice)
    noctalia.runAsync(argv, function(res)
        if res and res.exitCode ~= 0 then
            state.errorText = (res.stderr and res.stderr ~= "") and res.stderr or "Command failed"
            state.noticeText = nil
            render()
            return
        end
        state.errorText = nil
        state.noticeText = notice
        refreshStatus()
    end)
end

-- Continuous 0..360 rainbow gradient strip directly aligned with the Hue slider
local function buildSpectrumStrip(satPct)
    local segments = {}
    for i = 0, SPECTRUM_SEGMENTS - 1 do
        local hueDeg = math.floor((i / (SPECTRUM_SEGMENTS - 1)) * 360 + 0.5)
        local hex = hsvToHex(hueDeg, satPct, 100)
        table.insert(
            segments,
            ui.box({
                width = 15,
                height = 10,
                fill = hex,
                radius = 0,
            })
        )
    end
    return ui.row({ gap = 0, align = "center" }, segments)
end

local function buildModeGrid(buttons)
    local rows = {}
    local current = {}
    for _, btn in ipairs(buttons) do
        table.insert(current, btn)
        if #current == 3 then
            table.insert(rows, ui.row({ gap = 6 }, current))
            current = {}
        end
    end
    if #current > 0 then
        table.insert(rows, ui.row({ gap = 6 }, current))
    end
    return ui.column({ gap = 6 }, rows)
end

local function buildColorSliderBlock(title, hex, hueVal, satPct, enabled, onHueChange, onHueCommit)
    return ui.column({ gap = 5 }, {
        ui.row({ align = "center", justify = "space_between" }, {
            ui.label({ text = title, fontSize = 12, color = "on_surface_variant" }),
            ui.row({ align = "center", gap = 6 }, {
                ui.box({ width = 16, height = 16, fill = hex, radius = 8 }),
                ui.label({ text = hex, fontSize = 11, color = "on_surface_variant" }),
            }),
        }),
        buildSpectrumStrip(satPct),
        ui.slider({
            min = 0,
            max = 360,
            step = 1,
            value = hueVal,
            enabled = enabled,
            onChange = onHueChange,
            onDragEnd = onHueCommit,
        }),
    })
end

local function buildParamSliderBlock(title, effName, key, minV, maxV, stepV, defaultV, fmt)
    local cur = getEffectParam(effName, key, defaultV)
    return ui.column({ gap = 4 }, {
        ui.row({ align = "center", justify = "space_between" }, {
            ui.label({ text = title, fontSize = 12, color = "on_surface_variant" }),
            ui.label({ text = string.format(fmt, cur), fontSize = 12, fontWeight = "bold" }),
        }),
        ui.slider({
            min = minV,
            max = maxV,
            step = stepV,
            value = cur,
            enabled = state.online,
            onChange = function(value)
                local num = tonumber(value)
                if num then
                    setLocalEffectParam(effName, key, num)
                    render()
                end
            end,
            onDragEnd = function(value)
                local num = tonumber(value) or cur
                setLocalEffectParam(effName, key, num)
                runCommand({ "rgbd-ctl", "param", effName, key, string.format("%.3f", num) }, nil)
            end,
        }),
    })
end

local function appendEffectControls(children)
    local m = state.mode

    local function addColor1(label, useSat)
        local s = useSat and state.sat or 100
        table.insert(
            children,
            buildColorSliderBlock(
                label,
                state.palettePrimary,
                state.hue,
                s,
                state.online,
                function(value)
                    local num = tonumber(value)
                    if num then
                        state.hue = clamp(math.floor(num + 0.5), 0, 360)
                        state.palettePrimary = hsvToHex(state.hue, s, 100)
                        state.paletteSource = "custom"
                        render()
                    end
                end,
                function(value)
                    local num = tonumber(value) or state.hue
                    state.hue = clamp(math.floor(num + 0.5), 0, 360)
                    local hex = hsvToHex(state.hue, s, 100)
                    state.palettePrimary = hex
                    state.sync = false
                    runCommand({ "rgbd-ctl", "color", hex }, nil)
                end
            )
        )
    end

    local function addColor2(label)
        table.insert(
            children,
            buildColorSliderBlock(
                label,
                state.paletteSecondary,
                state.hue2,
                100,
                state.online,
                function(value)
                    local num = tonumber(value)
                    if num then
                        state.hue2 = clamp(math.floor(num + 0.5), 0, 360)
                        state.paletteSecondary = hsvToHex(state.hue2, 100, 100)
                        state.paletteSource = "custom"
                        render()
                    end
                end,
                function(value)
                    local num = tonumber(value) or state.hue2
                    state.hue2 = clamp(math.floor(num + 0.5), 0, 360)
                    local hex = hsvToHex(state.hue2, 100, 100)
                    state.paletteSecondary = hex
                    state.sync = false
                    runCommand({ "rgbd-ctl", "color", "--secondary", hex }, nil)
                end
            )
        )
    end

    local function addColor3(label)
        table.insert(
            children,
            buildColorSliderBlock(
                label,
                state.paletteAccent,
                state.hue3,
                100,
                state.online,
                function(value)
                    local num = tonumber(value)
                    if num then
                        state.hue3 = clamp(math.floor(num + 0.5), 0, 360)
                        state.paletteAccent = hsvToHex(state.hue3, 100, 100)
                        state.paletteSource = "custom"
                        render()
                    end
                end,
                function(value)
                    local num = tonumber(value) or state.hue3
                    state.hue3 = clamp(math.floor(num + 0.5), 0, 360)
                    local hex = hsvToHex(state.hue3, 100, 100)
                    state.paletteAccent = hex
                    state.sync = false
                    runCommand({ "rgbd-ctl", "color", "--accent", hex }, nil)
                end
            )
        )
    end

    local srcTag = state.sync and " · matugen" or ""
    if m == "static_theme" then
        addColor1("Color (" .. state.paletteSource .. ")", true)
        table.insert(
            children,
            ui.column({ gap = 4 }, {
                ui.row({ align = "center", justify = "space_between" }, {
                    ui.label({ text = "Saturation", fontSize = 11, color = "on_surface_variant" }),
                    ui.label({ text = string.format("%d%%", state.sat), fontSize = 11 }),
                }),
                ui.slider({
                    min = 0,
                    max = 100,
                    step = 1,
                    value = state.sat,
                    enabled = state.online,
                    onChange = function(value)
                        local num = tonumber(value)
                        if num then
                            state.sat = clamp(math.floor(num + 0.5), 0, 100)
                            state.palettePrimary = hsvToHex(state.hue, state.sat, 100)
                            state.paletteSource = "custom"
                            render()
                        end
                    end,
                    onDragEnd = function(value)
                        local num = tonumber(value) or state.sat
                        state.sat = clamp(math.floor(num + 0.5), 0, 100)
                        local hex = hsvToHex(state.hue, state.sat, 100)
                        state.palettePrimary = hex
                        state.sync = false
                        runCommand({ "rgbd-ctl", "color", hex }, nil)
                    end,
                }),
            })
        )
    elseif m == "breathing" then
        addColor1("Color 1" .. srcTag, false)
        addColor2("Color 2" .. srcTag)
        table.insert(children, buildParamSliderBlock("Speed (Hz)", "breathing", "speed", 0.05, 1.50, 0.05, 0.25, "%.2f"))
    elseif m == "rainbow" then
        table.insert(children, buildParamSliderBlock("Speed", "rainbow", "speed", 0.05, 1.00, 0.05, 0.15, "%.2f"))
        table.insert(children, buildParamSliderBlock("Wave Spread", "rainbow", "spread", 0.01, 0.25, 0.01, 0.08, "%.2f"))
    elseif m == "theme_wave" then
        addColor1("Color 1" .. srcTag, false)
        addColor2("Color 2" .. srcTag)
        addColor3("Color 3" .. srcTag)
        table.insert(children, buildParamSliderBlock("Speed", "theme_wave", "speed", 0.05, 1.00, 0.05, 0.25, "%.2f"))
    elseif m == "comet" then
        addColor1("Head Color" .. srcTag, false)
        addColor2("Tail Color" .. srcTag)
        table.insert(children, buildParamSliderBlock("Speed (LED/s)", "comet", "speed", 2, 30, 1, 10, "%.0f"))
        table.insert(children, buildParamSliderBlock("Tail Length", "comet", "tail", 2, 16, 1, 6, "%.0f"))
    elseif m == "sparkle" then
        addColor1("Base Color" .. srcTag, false)
        addColor2("Sparkle Color" .. srcTag)
        table.insert(children, buildParamSliderBlock("Twinkle Speed", "sparkle", "speed", 0.5, 5.0, 0.1, 1.8, "%.1f"))
    elseif m == "audio" then
        addColor1("Low / Base Color" .. srcTag, false)
        addColor2("Peak / Beat Color" .. srcTag)
        table.insert(children, buildParamSliderBlock("Sensitivity", "audio", "sensitivity", 0.5, 3.0, 0.1, 1.0, "%.1fx"))
    elseif m == "garland" then
        table.insert(children, buildParamSliderBlock("Blink Speed", "garland", "speed", 0.4, 3.5, 0.1, 1.2, "%.1fx"))
    elseif m == "fire" then
        table.insert(children, buildParamSliderBlock("Flame Speed", "fire", "speed", 0.5, 5.0, 0.1, 2.2, "%.1fx"))
    end
end

local function renderMainView()
    local activeCount = 0
    for _, dev in ipairs(state.devices) do
        if dev.enabled ~= false then
            activeCount = activeCount + 1
        end
    end

    local statusBadge = "offline"
    if state.online then
        if state.dryRun then
            statusBadge = "dry-run"
        elseif state.connected then
            statusBadge = string.format("%d/%d on", activeCount, #state.devices)
        else
            statusBadge = "waiting OpenRGB"
        end
    end

    local modeButtons = {}
    for _, modeName in ipairs(state.availableModes) do
        local m = modeName
        table.insert(
            modeButtons,
            ui.button({
                text = MODE_LABELS[m] or m,
                variant = (state.mode == m) and "primary" or "secondary",
                controlSize = "sm",
                enabled = state.online,
                onClick = function()
                    state.mode = m
                    render()
                    runCommand({ "rgbd-ctl", "mode", m }, nil)
                end,
            })
        )
    end

    local children = {
        ui.row({ align = "center", justify = "space_between", gap = 8 }, {
            ui.label({
                text = "ARGB Lighting",
                fontSize = 15,
                fontWeight = "bold",
                color = "primary",
            }),
            ui.row({ align = "center", gap = 6 }, {
                ui.label({
                    text = statusBadge,
                    fontSize = 12,
                    color = state.online and "on_surface_variant" or "error",
                }),
                ui.button({
                    glyph = "close",
                    variant = "ghost",
                    controlSize = "sm",
                    onClick = function()
                        panel.close()
                    end,
                }),
            }),
        }),
    }

    if state.errorText then
        table.insert(children, ui.label({ text = state.errorText, fontSize = 12, color = "error" }))
    elseif state.noticeText then
        table.insert(children, ui.label({ text = state.noticeText, fontSize = 11, color = "primary" }))
    end

    -- Collapsible effect selector
    local activeModeLabel = MODE_LABELS[state.mode] or state.mode
    local effectChildren = {
        ui.row({ align = "center", justify = "space_between" }, {
            ui.label({ text = "Effect", fontSize = 12, color = "on_surface_variant" }),
            ui.button({
                text = activeModeLabel .. (state.effectsExpanded and "  ▴" or "  ▾"),
                variant = "secondary",
                controlSize = "sm",
                enabled = state.online,
                onClick = function()
                    state.effectsExpanded = not state.effectsExpanded
                    render()
                end,
            }),
        }),
    }
    if state.effectsExpanded then
        table.insert(effectChildren, buildModeGrid(modeButtons))
    end
    table.insert(children, ui.column({ gap = 6 }, effectChildren))

    -- Brightness
    table.insert(
        children,
        ui.column({ gap = 4 }, {
            ui.row({ align = "center", justify = "space_between" }, {
                ui.label({ text = "Brightness", fontSize = 12, color = "on_surface_variant" }),
                ui.label({
                    text = string.format("%d%%", math.floor(state.brightness + 0.5)),
                    fontSize = 12,
                    fontWeight = "bold",
                }),
            }),
            ui.slider({
                min = 0,
                max = 100,
                step = 1,
                value = state.brightness,
                enabled = state.online,
                onChange = function(value)
                    local num = tonumber(value)
                    if num then
                        state.brightness = clamp(math.floor(num + 0.5), 0, 100)
                        render()
                    end
                end,
                onDragEnd = function(value)
                    local num = tonumber(value) or state.brightness
                    local clamped = clamp(math.floor(num + 0.5), 0, 100)
                    state.brightness = clamped
                    runCommand({ "rgbd-ctl", "brightness", tostring(clamped) }, nil)
                end,
            }),
        })
    )

    -- Inline controls for the active effect (colors + effect-specific sliders)
    appendEffectControls(children)

    -- Matugen Sync + 4 theme color roles (hidden for fixed-color effects)
    local isFixedPaletteMode = (state.mode == "garland" or state.mode == "fire" or state.mode == "rainbow")
    if not isFixedPaletteMode then
        local roleDefs = {
            { key = "primary", label = "1" },
            { key = "secondary", label = "2" },
            { key = "accent", label = "3" },
            { key = "highlight", label = "4" },
        }
        local roleButtons = {}
        for _, rd in ipairs(roleDefs) do
            local roleKey = rd.key
            local hex = state.matugenColors[roleKey] or "#89b4fa"
            local isSelected = state.sync and (state.themeRole == roleKey)
            table.insert(
                roleButtons,
                ui.row({ align = "center", gap = 4 }, {
                    ui.box({ width = 18, height = 18, fill = hex, radius = 9 }),
                    ui.button({
                        text = rd.label,
                        variant = isSelected and "primary" or "ghost",
                        controlSize = "sm",
                        enabled = state.online,
                        tooltip = roleKey .. " (" .. hex .. ")",
                        onClick = function()
                            state.sync = true
                            state.themeRole = roleKey
                            state.palettePrimary = hex
                            state.paletteSecondary = (roleKey == "primary") and state.matugenColors.secondary or state.matugenColors.primary
                            state.paletteSource = "matugen"
                            state.hue, state.sat = hexToHsv(hex)
                            state.hue2 = hexToHsv(state.paletteSecondary)
                            render()
                            runCommand({ "rgbd-ctl", "role", roleKey }, "Theme: " .. roleKey)
                        end,
                    }),
                })
            )
        end

        table.insert(
            children,
            ui.column({ gap = 6 }, {
                ui.row({ align = "center", justify = "space_between" }, {
                    ui.label({ text = "Matugen Sync", fontSize = 13 }),
                    ui.row({ align = "center", gap = 6 }, {
                        ui.button({
                            text = "Reload",
                            variant = "ghost",
                            controlSize = "sm",
                            enabled = state.online,
                            tooltip = "Reload Matugen palette from disk",
                            onClick = function()
                                runCommand({ "rgbd-ctl", "reload" }, "Matugen palette reloaded")
                            end,
                        }),
                        ui.toggle({
                            checked = state.sync,
                            enabled = state.online,
                            onChange = function(value)
                                local enabled = (value == true or value == "true")
                                state.sync = enabled
                                if enabled then
                                    state.palettePrimary = state.matugenColors[state.themeRole] or state.matugenColors.primary
                                    state.paletteSecondary = (state.themeRole == "primary") and state.matugenColors.secondary or state.matugenColors.primary
                                    state.paletteAccent = state.matugenColors.accent
                                    state.paletteSource = "matugen"
                                elseif type(state.customColors) == "table" then
                                    state.palettePrimary = state.customColors.primary or state.palettePrimary
                                    state.paletteSecondary = state.customColors.secondary or state.paletteSecondary
                                    state.paletteAccent = state.customColors.accent or state.paletteAccent
                                    state.paletteSource = "custom"
                                end
                                state.hue, state.sat = hexToHsv(state.palettePrimary)
                                state.hue2 = hexToHsv(state.paletteSecondary)
                                state.hue3 = hexToHsv(state.paletteAccent)
                                render()
                                runCommand(
                                    { "rgbd-ctl", "sync", enabled and "on" or "off" },
                                    enabled and "Matugen sync enabled" or "Custom color mode"
                                )
                            end,
                        }),
                    }),
                }),
                ui.row({ gap = 6, align = "center", justify = "space_between" }, roleButtons),
            })
        )
    end

    -- Devices submenu + refresh
    table.insert(
        children,
        ui.row({ gap = 8, justify = "space_between" }, {
            ui.button({
                text = string.format("Devices (%d/%d) ›", activeCount, #state.devices),
                variant = "secondary",
                controlSize = "sm",
                enabled = state.online and #state.devices > 0,
                onClick = function()
                    state.view = "devices"
                    state.noticeText = nil
                    render()
                end,
            }),
            ui.button({
                text = "Refresh",
                variant = "ghost",
                controlSize = "sm",
                tooltip = "Refresh daemon status and device list",
                onClick = function()
                    state.noticeText = "Refreshed"
                    refreshStatus()
                end,
            }),
        })
    )

    return ui.column({ gap = 10 }, children)
end

local function renderDevicesView()
    local children = {
        ui.row({ align = "center", justify = "space_between", gap = 8 }, {
            ui.button({
                text = "‹ Back",
                variant = "ghost",
                controlSize = "sm",
                onClick = function()
                    state.view = "main"
                    render()
                end,
            }),
            ui.label({
                text = "Devices",
                fontSize = 15,
                fontWeight = "bold",
                color = "primary",
            }),
            ui.button({
                glyph = "close",
                variant = "ghost",
                controlSize = "sm",
                onClick = function()
                    panel.close()
                end,
            }),
        }),
    }

    if #state.devices == 0 then
        table.insert(
            children,
            ui.label({ text = "No OpenRGB devices detected", fontSize = 12, color = "on_surface_variant" })
        )
    else
        for _, dev in ipairs(state.devices) do
            local devId = dev.id
            local isEnabled = (dev.enabled ~= false)
            local metaParts = { string.format("%d LEDs", dev.leds or 0) }
            if not isEnabled then
                table.insert(metaParts, "OFF")
            else
                if dev.override_mode then
                    table.insert(metaParts, MODE_LABELS[dev.override_mode] or dev.override_mode)
                end
                if dev.override_brightness ~= nil then
                    table.insert(metaParts, string.format("%d%%", dev.override_brightness))
                end
                if dev.override_color then
                    table.insert(metaParts, dev.override_color)
                end
                if dev.color_order and dev.color_order ~= "rgb" then
                    table.insert(metaParts, string.upper(dev.color_order))
                end
                if #metaParts == 1 then
                    table.insert(metaParts, "global")
                end
            end

            table.insert(
                children,
                ui.row({ align = "center", justify = "space_between", gap = 8 }, {
                    ui.column({ gap = 2 }, {
                        ui.label({
                            text = dev.display_name or dev.name or devId,
                            fontSize = 13,
                            fontWeight = "bold",
                        }),
                        ui.label({
                            text = table.concat(metaParts, " · "),
                            fontSize = 11,
                            color = isEnabled and "on_surface_variant" or "error",
                        }),
                    }),
                    ui.row({ align = "center", gap = 6 }, {
                        ui.toggle({
                            checked = isEnabled,
                            onChange = function(value)
                                local on = (value == true or value == "true")
                                dev.enabled = on
                                render()
                                runCommand({ "rgbd-ctl", "device", devId, on and "enable" or "disable" }, nil)
                            end,
                        }),
                        ui.button({
                            text = "Tune ›",
                            variant = "secondary",
                            controlSize = "sm",
                            onClick = function()
                                state.selectedDeviceId = devId
                                state.devBrightnessDraft = dev.override_brightness or state.brightness
                                local col = dev.override_color or dev.effective_color or state.palettePrimary
                                state.devHue, state.devSat = hexToHsv(col)
                                state.view = "device_detail"
                                render()
                            end,
                        }),
                    }),
                })
            )
        end
    end

    return ui.column({ gap = 12 }, children)
end

local function renderDeviceDetailView()
    local dev = findSelectedDevice()
    if not dev then
        state.view = "devices"
        return renderDevicesView()
    end

    local devId = dev.id
    local isEnabled = (dev.enabled ~= false)
    local effBright = state.devBrightnessDraft or dev.override_brightness or state.brightness
    local brightLabel = (dev.override_brightness ~= nil) and "custom" or "global"
    local effColor = dev.override_color or dev.effective_color or state.palettePrimary
    local colorLabel = dev.override_color and "custom" or "global"

    local modeButtons = {
        ui.button({
            text = "Global",
            variant = (dev.override_mode == nil) and "primary" or "secondary",
            controlSize = "sm",
            enabled = isEnabled,
            onClick = function()
                runCommand({ "rgbd-ctl", "device", devId, "mode", "inherit" }, nil)
            end,
        }),
    }
    for _, modeName in ipairs(state.availableModes) do
        local m = modeName
        table.insert(
            modeButtons,
            ui.button({
                text = MODE_LABELS[m] or m,
                variant = (dev.override_mode == m) and "primary" or "secondary",
                controlSize = "sm",
                enabled = isEnabled,
                onClick = function()
                    runCommand({ "rgbd-ctl", "device", devId, "mode", m }, nil)
                end,
            })
        )
    end

    local children = {
        ui.row({ align = "center", justify = "space_between", gap = 8 }, {
            ui.button({
                text = "‹ Devices",
                variant = "ghost",
                controlSize = "sm",
                onClick = function()
                    state.view = "devices"
                    render()
                end,
            }),
            ui.label({
                text = dev.display_name or dev.name or devId,
                fontSize = 13,
                fontWeight = "bold",
                color = "primary",
            }),
            ui.button({
                glyph = "close",
                variant = "ghost",
                controlSize = "sm",
                onClick = function()
                    panel.close()
                end,
            }),
        }),

        ui.row({ align = "center", justify = "space_between" }, {
            ui.label({ text = "Enabled", fontSize = 13 }),
            ui.toggle({
                checked = isEnabled,
                onChange = function(value)
                    local on = (value == true or value == "true")
                    dev.enabled = on
                    render()
                    runCommand({ "rgbd-ctl", "device", devId, on and "enable" or "disable" }, nil)
                end,
            }),
        }),

        ui.column({ gap = 6 }, {
            ui.label({ text = "Effect", fontSize = 12, color = "on_surface_variant" }),
            buildModeGrid(modeButtons),
        }),

        ui.column({ gap = 6 }, {
            ui.row({ align = "center", justify = "space_between" }, {
                ui.label({ text = "Brightness (" .. brightLabel .. ")", fontSize = 12, color = "on_surface_variant" }),
                ui.label({ text = string.format("%d%%", math.floor(effBright + 0.5)), fontSize = 12, fontWeight = "bold" }),
            }),
            ui.slider({
                min = 0,
                max = 100,
                step = 1,
                value = effBright,
                enabled = isEnabled,
                onChange = function(value)
                    local num = tonumber(value)
                    if num then
                        state.devBrightnessDraft = clamp(math.floor(num + 0.5), 0, 100)
                        render()
                    end
                end,
                onDragEnd = function(value)
                    local num = tonumber(value) or effBright
                    local clamped = clamp(math.floor(num + 0.5), 0, 100)
                    state.devBrightnessDraft = clamped
                    runCommand({ "rgbd-ctl", "device", devId, "brightness", tostring(clamped) }, nil)
                end,
            }),
        }),

        ui.column({ gap = 6 }, {
            ui.row({ align = "center", justify = "space_between" }, {
                ui.label({ text = "Color (" .. colorLabel .. ")", fontSize = 12, color = "on_surface_variant" }),
                ui.row({ align = "center", gap = 6 }, {
                    ui.box({ width = 16, height = 16, fill = effColor, radius = 8 }),
                    ui.label({ text = effColor, fontSize = 11, color = "on_surface_variant" }),
                }),
            }),
            buildSpectrumStrip(100),
            ui.slider({
                min = 0,
                max = 360,
                step = 1,
                value = state.devHue,
                enabled = isEnabled,
                onChange = function(value)
                    local num = tonumber(value)
                    if num then
                        state.devHue = clamp(math.floor(num + 0.5), 0, 360)
                        dev.override_color = hsvToHex(state.devHue, 100, 100)
                        render()
                    end
                end,
                onDragEnd = function(value)
                    local num = tonumber(value) or state.devHue
                    state.devHue = clamp(math.floor(num + 0.5), 0, 360)
                    local hex = hsvToHex(state.devHue, 100, 100)
                    dev.override_color = hex
                    runCommand({ "rgbd-ctl", "device", devId, "color", hex }, nil)
                end,
            }),
        }),

        ui.row({ align = "center", justify = "space_between" }, {
            ui.label({ text = "Channel Order", fontSize = 12, color = "on_surface_variant" }),
            ui.row({ gap = 6 }, {
                ui.button({
                    text = "RGB",
                    variant = ((dev.color_order or "rgb") == "rgb") and "primary" or "secondary",
                    controlSize = "sm",
                    onClick = function()
                        dev.color_order = "rgb"
                        render()
                        runCommand({ "rgbd-ctl", "device", devId, "order", "rgb" }, nil)
                    end,
                }),
                ui.button({
                    text = "GRB",
                    variant = (dev.color_order == "grb") and "primary" or "secondary",
                    controlSize = "sm",
                    onClick = function()
                        dev.color_order = "grb"
                        render()
                        runCommand({ "rgbd-ctl", "device", devId, "order", "grb" }, nil)
                    end,
                }),
            }),
        }),

        ui.button({
            text = "Reset Device to Global",
            variant = "ghost",
            controlSize = "sm",
            onClick = function()
                state.devBrightnessDraft = nil
                runCommand({ "rgbd-ctl", "device", devId, "reset" }, nil)
            end,
        }),
    }

    return ui.column({ gap = 10 }, children)
end

render = function()
    if state.view == "devices" then
        panel.render(renderDevicesView())
    elseif state.view == "device_detail" then
        panel.render(renderDeviceDetailView())
    else
        panel.render(renderMainView())
    end
end

refreshStatus = function()
    noctalia.runAsync({ "rgbd-ctl", "status", "--json" }, function(res)
        if not res or res.exitCode ~= 0 then
            state.online = false
            state.errorText = "rgbd daemon is not running"
            render()
            return
        end

        local data, err = noctalia.json.decode(res.stdout or "")
        if not data or err then
            state.online = false
            state.errorText = "Invalid JSON from rgbd-ctl"
            render()
            return
        end

        state.online = true
        state.errorText = nil
        state.mode = tostring(data.mode or state.mode)
        if type(data.available_modes) == "table" and #data.available_modes > 0 then
            state.availableModes = data.available_modes
        end
        state.brightness = tonumber(data.brightness) or state.brightness
        state.sync = (data.sync == true)
        state.themeRole = tostring(data.theme_role or state.themeRole)
        state.connected = (data.connected == true)
        state.dryRun = (data.dry_run == true)
        state.devices = (type(data.devices) == "table") and data.devices or {}
        if type(data.effect_params) == "table" then
            state.effectParams = data.effect_params
        end

        if type(data.matugen_palette) == "table" then
            state.matugenColors = {
                primary = tostring(data.matugen_palette.primary or state.matugenColors.primary),
                secondary = tostring(data.matugen_palette.secondary or state.matugenColors.secondary),
                accent = tostring(data.matugen_palette.accent or state.matugenColors.accent),
                highlight = tostring(data.matugen_palette.highlight or state.matugenColors.highlight),
            }
        end

        if type(data.custom_palette) == "table" then
            state.customColors = {
                primary = tostring(data.custom_palette.primary or state.palettePrimary),
                secondary = tostring(data.custom_palette.secondary or state.paletteSecondary),
                accent = tostring(data.custom_palette.accent or state.paletteAccent),
            }
        end

        if type(data.palette) == "table" then
            state.palettePrimary = tostring(data.palette.primary or state.palettePrimary)
            state.paletteSecondary = tostring(data.palette.secondary or state.paletteSecondary)
            state.paletteAccent = tostring(data.palette.accent or state.paletteAccent)
            state.hue, state.sat = hexToHsv(state.palettePrimary)
            state.hue2 = hexToHsv(state.paletteSecondary)
            state.hue3 = hexToHsv(state.paletteAccent)
            state.paletteSource = tostring(data.palette.source or state.paletteSource)
        end

        local sel = findSelectedDevice()
        if sel then
            state.devBrightnessDraft = sel.override_brightness or state.brightness
        end

        render()
    end)
end

function onOpen()
    state.view = "main"
    state.effectsExpanded = false
    state.noticeText = nil
    render()
    refreshStatus()
end
