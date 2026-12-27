--!nonstrict
-- Noctalia v5 bar widget for rgbd-ctl

local PANEL_ID = "local/rgbd:control"
local POLL_MS = 5000

local function applyStatus(data)
    local mode = tostring(data.mode or "unknown")
    local brightness = tonumber(data.brightness) or 0
    local syncText = data.sync and "on" or "off"
    local backend = data.dry_run and "dry-run" or (data.connected and "connected" or "waiting")

    barWidget.setGlyph("palette")
    barWidget.setText(tostring(math.floor(brightness + 0.5)) .. "%")
    barWidget.setTooltip(
        string.format(
            "ARGB: %s | %d%% | sync: %s (%s)\nLMB: panel | MMB: toggle sync | RMB: reload",
            mode,
            math.floor(brightness + 0.5),
            syncText,
            backend
        )
    )
end

local function refresh()
    noctalia.runAsync({ "rgbd-ctl", "status", "--json" }, function(res)
        if not res or res.exitCode ~= 0 then
            barWidget.setGlyph("palette")
            barWidget.setText("off")
            barWidget.setTooltip("rgbd is not running\nLMB: open panel")
            return
        end

        local data, err = noctalia.json.decode(res.stdout or "")
        if not data or err then
            barWidget.setText("err")
            barWidget.setTooltip("Failed to parse rgbd-ctl output")
            return
        end

        applyStatus(data)
    end)
end

function update()
    noctalia.setUpdateInterval(POLL_MS)
    refresh()
end

function onClick(button)
    if button == "middle" then
        noctalia.runAsync({ "rgbd-ctl", "sync", "toggle" }, function()
            refresh()
        end)
    elseif button == "right" then
        noctalia.runAsync({ "rgbd-ctl", "reload" }, function()
            refresh()
        end)
    else
        noctalia.togglePanel(PANEL_ID)
    end
end
