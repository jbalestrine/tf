sub init()
    m.iptvPanel = m.top.findNode("iptvPanel")
    m.player = m.top.findNode("iptvPlayer")
    m.channelPreview = m.top.findNode("channelPreview")
    m.channelPreviewBackground = m.top.findNode("channelPreviewBackground")
    m.channelPreviewLabel = m.top.findNode("channelPreviewLabel")
    m.playerStatusBackground = m.top.findNode("playerStatusBackground")
    m.playerStatus = m.top.findNode("playerStatus")
    m.miniPlayerBackground = m.top.findNode("miniPlayerBackground")
    m.miniPlayerLabel = m.top.findNode("miniPlayerLabel")
    m.playerMini = false
    m.currentChannel = invalid
    m.currentStreamFormat = ""
    m.fallbackAttempted = false
    m.triedUrl = ""
    m.triedFormats = {}
    m.slotBar = m.top.findNode("slotBar")
    m.slotBarTimer = m.top.findNode("slotBarTimer")
    m.slotBarPinned = false
    if m.slotBarTimer <> invalid then m.slotBarTimer.observeField("fire", "onSlotBarTimer")
    m.upNextBackground = m.top.findNode("upNextBackground")
    m.upNextTitle = m.top.findNode("upNextTitle")
    m.upNextHint = m.top.findNode("upNextHint")
    m.upNextTimer = m.top.findNode("upNextTimer")
    m.upNextSeconds = 0
    if m.upNextTimer <> invalid then m.upNextTimer.observeField("fire", "onUpNextTick")

    if m.iptvPanel <> invalid
        m.iptvPanel.observeField("selectedChannel", "onChannelSelected")
        m.iptvPanel.observeField("previewChannel", "onPreviewChannelChanged")
        m.iptvPanel.observeField("playerCommand", "onPlayerCommand")
        m.iptvPanel.callFunc("load", invalid)
        m.iptvPanel.setFocus(true)
        showIntro()
    end if
    m.progressClock = CreateObject("roTimespan")
    if m.player <> invalid
        m.player.observeField("state", "onPlayerStateChanged")
        m.player.notificationInterval = 5
        m.player.observeField("position", "onPlayerPosition")
    end if
end sub

' Continue Watching: the panel stores the resume point (throttled to one report every 30 s while playing).
sub reportProgress(finished as Boolean)
    if m.currentChannel = invalid or m.iptvPanel = invalid then return
    position = m.player.position
    if position = invalid then position = 0
    if not finished and position < 1 then return
    duration = m.player.duration
    if duration = invalid then duration = 0
    m.progressClock.Mark()
    m.iptvPanel.playbackProgress = {url: m.currentChannel.url, position: int(position), duration: int(duration), finished: finished}
end sub

sub onPlayerPosition()
    if m.player.state <> "playing" then return
    if m.progressClock.TotalSeconds() >= 30 then reportProgress(false)
end sub

sub onPreviewChannelChanged(msg as Object)
    channel = msg.GetData()
    if channel = invalid
        m.channelPreview.control = "stop"
        m.channelPreview.visible = false
        m.channelPreviewBackground.visible = false
        m.channelPreviewLabel.visible = false
        return
    end if
    if channel.url = "" or m.player.visible then return
    streamFormat = channel.stream_format
    if streamFormat = invalid or streamFormat = "" then streamFormat = inferStreamFormat(channel.url)
    if channel.use_default_playback = true then streamFormat = "default"
    if streamFormat = "unsupported" then
        m.channelPreview.control = "stop"
        m.channelPreview.visible = false
        m.channelPreviewBackground.visible = false
        m.channelPreviewLabel.visible = false
        return
    end if
    preview = CreateObject("roSGNode", "ContentNode")
    preview.url = channel.url
    if streamFormat <> "default" then preview.streamFormat = streamFormat
    preview.title = channel.name
    if not setPlaybackHeaders(m.channelPreview, channel)
        m.channelPreview.visible = false
        return
    end if
    m.channelPreview.content = preview
    m.channelPreview.control = "play"
    m.channelPreview.visible = true
    m.channelPreviewBackground.visible = true
    m.channelPreviewLabel.visible = true
    m.channelPreviewLabel.text = "PREVIEW: " + channel.name
end sub

sub onChannelSelected(msg as Object)
    startChannel(msg.GetData())
end sub

' Send to TV (ECP input or launch deep link) arrives here from main.brs.
sub onRemoteChannel(msg as Object)
    channel = msg.GetData()
    if type(channel) <> "roAssociativeArray" or channel.url = invalid or channel.url = "" then return
    removeIntro()
    m.iptvPanel.previewChannel = invalid
    startChannel(channel)
end sub

' Settings > Intro animation stores "" (on with sound), "silent" or "off" in the MasterChiefSettings registry.
sub showIntro()
    m.intro = invalid
    mode = CreateObject("roRegistrySection", "MasterChiefSettings").Read("intro")
    if mode = "off" then return
    m.intro = m.top.createChild("IntroSplash")
    m.intro.id = "introSplash"
    m.intro.muted = (mode = "silent")
    m.intro.observeField("done", "onIntroDone")
    m.intro.setFocus(true)
    m.intro.callFunc("start", invalid)
end sub

sub onIntroDone()
    removeIntro()
end sub

sub removeIntro()
    if m.intro = invalid then return
    intro = m.intro
    m.intro = invalid
    intro.unobserveField("done")
    intro.callFunc("finish", {instant: true})
    m.top.removeChild(intro)
    if not m.player.visible then m.iptvPanel.setFocus(true)
end sub

sub startChannel(channel as Dynamic)
    if channel = invalid or channel.url = invalid or channel.url = "" then return
    if m.playerMini and m.currentChannel <> invalid and m.currentChannel.url = channel.url
        maximizePlayer()
        return
    end if

    streamFormat = channel.stream_format
    if streamFormat = invalid or streamFormat = "" then
        streamFormat = inferStreamFormat(channel.url)
    end if
    if channel.use_default_playback = true then streamFormat = "default"
    if streamFormat = "unsupported"
        showPlayerStatus("Roku cannot play this file type. Choose an HLS (.m3u8), transport-stream (.ts), MP4, or MKV entry.")
        return
    end if

    if m.player.visible and m.player.state <> "finished" then reportProgress(false)
    hideUpNext()
    m.currentChannel = channel
    m.progressClock.Mark()
    m.currentStreamFormat = streamFormat
    m.fallbackAttempted = false
    m.triedUrl = ""
    m.channelPreview.control = "stop"
    m.channelPreview.visible = false
    m.channelPreviewBackground.visible = false
    m.channelPreviewLabel.visible = false
    m.playerStatusBackground.visible = false
    setPlayerLayout(false)
    m.iptvPanel.visible = false
    m.player.visible = true
    startChannelPlayback(streamFormat)
    m.player.setFocus(true)
end sub

sub setPlayerLayout(mini as Boolean)
    m.playerMini = mini
    if mini
        m.player.translation = [890, 350]
        m.player.width = 340
        m.player.height = 190
        m.player.enableUI = false
    else
        m.player.translation = [0, 0]
        m.player.width = 1280
        m.player.height = 720
        m.player.enableUI = true
    end if
    m.miniPlayerBackground.visible = mini
    m.miniPlayerLabel.visible = mini
    m.iptvPanel.miniPlayerActive = mini
end sub

sub minimizePlayer()
    hideSlotBar()
    m.playerStatusBackground.visible = false
    setPlayerLayout(true)
    m.miniPlayerLabel.text = "MINI: " + m.currentChannel.name
    m.iptvPanel.visible = true
    m.iptvPanel.setFocus(true)
end sub

sub maximizePlayer()
    if not m.playerMini then return
    setPlayerLayout(false)
    m.iptvPanel.visible = false
    m.player.setFocus(true)
end sub

sub closePlayer()
    hideSlotBar()
    hideUpNext()
    if m.player.state <> "finished" then reportProgress(false)
    m.player.control = "stop"
    m.player.visible = false
    m.playerStatusBackground.visible = false
    setPlayerLayout(false)
    m.iptvPanel.visible = true
    m.iptvPanel.setFocus(true)
end sub

sub onPlayerCommand(msg as Object)
    command = msg.GetData()
    if not m.player.visible then return
    if command = "maximize"
        maximizePlayer()
    else if command = "stop"
        closePlayer()
    end if
end sub

sub startChannelPlayback(streamFormat as String)
    streamData = CreateObject("roSGNode", "ContentNode")
    streamData.url = m.currentChannel.url
    if m.triedUrl <> m.currentChannel.url
        m.triedUrl = m.currentChannel.url
        m.triedFormats = {}
    end if
    m.triedFormats[streamFormat] = true
    if streamFormat <> "default" then streamData.streamFormat = streamFormat
    streamData.title = m.currentChannel.name
    if m.currentChannel.resume_position <> invalid and m.currentChannel.resume_position > 0 then streamData.PlayStart = m.currentChannel.resume_position
    if not setPlaybackHeaders(m.player, m.currentChannel)
        showPlayerStatus("Could not configure the stream's HTTP headers.")
        return
    end if
    m.currentStreamFormat = streamFormat
    if streamFormat = "default"
        showPlayerStatus("Trying Roku default playback...")
    else
        showPlayerStatus("Trying playback as " + UCase(streamFormat) + "...")
    end if
    m.player.content = streamData
    m.player.control = "play"
end sub

function setPlaybackHeaders(player as Object, channel as Object) as Boolean
    agent = CreateObject("roHttpAgent")
    if agent = invalid then return false
    headers = {}
    if channel.http_headers <> invalid and type(channel.http_headers) = "roAssociativeArray"
        headers = channel.http_headers
    end if
    if headers.count() > 0
        if not agent.SetHeaders(headers) then return false
    end if
    return player.setHttpAgent(agent)
end function

sub onPlayerStateChanged()
    state = m.player.state
    if state = "playing"
        m.playerStatusBackground.visible = false
        if m.playerMini then m.miniPlayerLabel.text = "MINI: " + m.currentChannel.name
        return
    end if
    if state = "finished" then reportProgress(true)
    if state = "finished" and m.playerMini
        closePlayer()
        return
    end if
    if state = "finished"
        showUpNext()
        return
    end if
    if state <> "error" then return

    logPlaybackError()
    if playbackTimedOut()
        showPlayerStatus("The stream request timed out. Check the Roku network and provider's live-stream availability.")
        return
    end if
    ' Cycle through the remaining formats; the first attempt is never changed, so working streams are unaffected.
    if m.currentStreamFormat <> "unsupported" and not isExplicitHlsManifest(m.currentChannel.url)
        alternateFormat = nextUntriedFormat()
        if alternateFormat <> ""
            m.fallbackAttempted = true
            showPlayerStatus(UCase(m.currentStreamFormat) + " failed. Auto-scanning with " + UCase(alternateFormat) + "...")
            startChannelPlayback(alternateFormat)
            return
        end if
    end if

    detail = "Roku playback failed"
    if m.fallbackAttempted then detail = "All playback format attempts (HLS, TS, DASH, MP4, MKV) failed"
    code = m.player.errorCode
    if code <> invalid then detail = detail + " (error " + stri(code).trim() + ")"
    if code = -5
        showPlayerStatus(detail + ". Roku could not decode this media. Try another format or a supported codec.")
    else
        showPlayerStatus(detail + ". Check the stream format, codec support, or provider headers.")
    end if
end sub

function nextUntriedFormat() as String
    for each candidate in ["hls", "mp2ts", "dash", "mp4", "mkv"]
        if not m.triedFormats.doesExist(candidate) then return candidate
    end for
    return ""
end function

function playbackTimedOut() as Boolean
    diagnostic = LCase(m.player.errorMsg)
    info = m.player.errorInfo
    if type(info) = "roAssociativeArray"
        messageType = type(info.dbgmsg)
        if messageType = "roString" or messageType = "String" then diagnostic = diagnostic + " " + LCase(info.dbgmsg)
    end if
    return Instr(1, diagnostic, "timeout") > 0 or Instr(1, diagnostic, "timed out") > 0
end function

function isExplicitHlsManifest(url as String) as Boolean
    path = LCase(url)
    queryStart = Instr(1, path, "?")
    if queryStart > 0 then path = Left(path, queryStart - 1)
    fragmentStart = Instr(1, path, "#")
    if fragmentStart > 0 then path = Left(path, fragmentStart - 1)
    return Right(path, 5) = ".m3u8"
end function

sub logPlaybackError()
    category = "unknown"
    codec = "unknown"
    reason = ""
    internalCode = 0
    diagnostic = LCase(m.player.errorMsg)
    info = m.player.errorInfo
    if type(info) = "roAssociativeArray"
        if info.category = "http" or info.category = "drm" or info.category = "mediaerror" or info.category = "mediaplayer"
            category = info.category
        end if
        messageType = type(info.dbgmsg)
        if messageType = "roString" or messageType = "String"
            diagnostic = diagnostic + " " + LCase(info.dbgmsg)
            for each name in ["aac", "hevc", "h264", "h.264", "av1", "vp9", "mpeg", "mkv"]
                if Instr(1, diagnostic, name) > 0 then codec = name
            end for
        end if
        if type(info.errcode) = "roInt" or type(info.errcode) = "Integer" then internalCode = info.errcode
    end if
    for each name in ["http", "network", "connect", "timeout", "dns", "ssl", "certificate", "manifest", "playlist", "format", "unsupported", "decoder", "parse", "drm", "401", "403", "404", "429", "500"]
        if Instr(1, diagnostic, name) > 0 then reason = reason + name + " "
    end for
    print "Playback diagnostic: format="; m.currentStreamFormat; " code="; m.player.errorCode; " category="; category; " internal="; internalCode; " codec_hint="; codec; " hints="; reason
end sub

sub showPlayerStatus(message as String)
    if m.playerMini
        m.miniPlayerLabel.text = message
        return
    end if
    m.playerStatus.text = message
    m.playerStatusBackground.visible = true
end sub

function inferStreamFormat(url as String) as String
    normalized = LCase(url)
    if Instr(1, normalized, "output=ts") > 0 or Instr(1, normalized, "format=ts") > 0 or Instr(1, normalized, "output=mp2ts") > 0 or Instr(1, normalized, "format=mp2ts") > 0 or Instr(1, normalized, "container=mp2ts") > 0 or Instr(1, normalized, "stream_format=mp2ts") > 0
        return "mp2ts"
    end if
    if Instr(1, normalized, "output=m3u8") > 0 or Instr(1, normalized, "format=hls") > 0 or Instr(1, normalized, "output=hls") > 0 or Instr(1, normalized, "container=m3u8") > 0 or Instr(1, normalized, "stream_format=hls") > 0
        return "hls"
    end if
    queryStart = Instr(1, normalized, "?")
    if queryStart > 0 then normalized = Left(normalized, queryStart - 1)
    fragmentStart = Instr(1, normalized, "#")
    if fragmentStart > 0 then normalized = Left(normalized, fragmentStart - 1)
    if Right(normalized, 5) = ".m3u8" then return "hls"
    if Instr(1, normalized, ".mpd/") > 0 then return "dash"
    if Right(normalized, 3) = ".ts" then return "mp2ts"
    if Right(normalized, 4) = ".mp4" or Right(normalized, 4) = ".m4v" then return "mp4"
    if Right(normalized, 4) = ".mkv" then return "mkv"
    if Right(normalized, 4) = ".mov" then return "mov"
    if Right(normalized, 4) = ".mp3" then return "mp3"
    if Right(normalized, 4) = ".mpd" then return "dash"
    if Right(normalized, 4) = ".avi" or Right(normalized, 4) = ".m3u" then return "unsupported"
    return "hls"
end function

' ---- Multi-View slots: pinned in the panel, switched here while full screen ----

function slotIndexFor(url as Dynamic, slots as Dynamic) as Integer
    if url = invalid or type(slots) <> "roArray" then return -1
    for i = 0 to slots.count() - 1
        if type(slots[i]) = "roAssociativeArray" and slots[i].url = url then return i
    end for
    return -1
end function

function stepSlot(current as Integer, delta as Integer, count as Integer) as Integer
    if count <= 0 then return -1
    if current < 0
        if delta < 0 then return count - 1
        return 0
    end if
    return ((current + delta) mod count + count) mod count
end function

function currentSlots() as Object
    slots = m.iptvPanel.slots
    if type(slots) <> "roArray" then return []
    return slots
end function

sub switchSlot(delta as Integer)
    slots = currentSlots()
    if slots.count() = 0
        showPlayerStatus("No Multi-View slots yet. In the list, press REPLAY on up to 8 titles to pin them, then UP / DOWN here flips between them.")
        return
    end if
    currentUrl = invalid
    if m.currentChannel <> invalid then currentUrl = m.currentChannel.url
    index = stepSlot(slotIndexFor(currentUrl, slots), delta, slots.count())
    if slots[index].url <> currentUrl then startChannel(slots[index])
    showSlotBar(index)
end sub

sub showSlotBar(active as Integer)
    if m.slotBar = invalid then return
    slots = currentSlots()
    m.slotBar.removeChildrenIndex(m.slotBar.getChildCount(), 0)
    title = m.slotBar.createChild("Label")
    title.translation = [24, 0]
    title.width = 1232
    title.height = 24
    title.font = "font:SmallBoldSystemFont"
    title.color = "0xE1ECF8FF"
    hint = "UP / DOWN: switch slot    *: keep this bar open"
    if m.slotBarPinned then hint = "UP / DOWN: switch slot    *: hide this bar"
    title.text = "MULTI-VIEW SLOTS    " + hint
    for i = 0 to 7
        tile = m.slotBar.createChild("Rectangle")
        tile.translation = [24 + i * 154, 28]
        tile.width = 148
        tile.height = 62
        tile.color = "0x0E1726EE"
        if i = active then tile.color = "0x0078D4FF"
        lbl = tile.createChild("Label")
        lbl.translation = [8, 6]
        lbl.width = 132
        lbl.height = 50
        lbl.wrap = true
        lbl.maxLines = 2
        lbl.font = "font:SmallestSystemFont"
        lbl.color = "0xFFFFFFFF"
        if i < slots.count()
            lbl.text = stri(i + 1).trim() + "  " + slots[i].name
        else
            lbl.text = stri(i + 1).trim() + "  (empty)"
            lbl.color = "0x839BC0FF"
        end if
    end for
    m.slotBar.visible = true
    if m.slotBarTimer <> invalid
        m.slotBarTimer.control = "stop"
        if not m.slotBarPinned then m.slotBarTimer.control = "start"
    end if
end sub

sub hideSlotBar()
    m.slotBarPinned = false
    if m.slotBarTimer <> invalid then m.slotBarTimer.control = "stop"
    if m.slotBar <> invalid then m.slotBar.visible = false
end sub

sub onSlotBarTimer()
    if not m.slotBarPinned and m.slotBar <> invalid then m.slotBar.visible = false
end sub

sub toggleSlotBar()
    if m.slotBar <> invalid and m.slotBar.visible and m.slotBarPinned
        hideSlotBar()
        return
    end if
    m.slotBarPinned = true
    currentUrl = invalid
    if m.currentChannel <> invalid then currentUrl = m.currentChannel.url
    showSlotBar(slotIndexFor(currentUrl, currentSlots()))
end sub

' ---- Up Next: when a series episode ends, count down and play the show's next episode ----

sub showUpNext()
    if m.upNextBackground = invalid or m.currentChannel = invalid then return
    upNext = m.iptvPanel.callFunc("upNextEpisode", {url: m.currentChannel.url})
    if type(upNext) <> "roAssociativeArray" or upNext.name = invalid then return
    m.upNextName = upNext.name
    m.upNextSeconds = 10
    renderUpNext()
    m.upNextBackground.visible = true
    m.upNextTimer.control = "start"
    m.player.setFocus(true)
end sub

sub renderUpNext()
    m.upNextTitle.text = "UP NEXT: " + m.upNextName
    m.upNextHint.text = "Starting in " + stri(m.upNextSeconds).trim() + "s    OK: play now    BACK: cancel"
end sub

sub onUpNextTick()
    if m.upNextBackground = invalid or not m.upNextBackground.visible then return
    m.upNextSeconds = m.upNextSeconds - 1
    if m.upNextSeconds <= 0
        playUpNext()
        return
    end if
    renderUpNext()
end sub

sub playUpNext()
    hideUpNext()
    m.iptvPanel.callFunc("playUpNext", invalid)
end sub

sub hideUpNext()
    if m.upNextTimer <> invalid then m.upNextTimer.control = "stop"
    if m.upNextBackground <> invalid then m.upNextBackground.visible = false
end sub

function upNextVisible() as Boolean
    return m.upNextBackground <> invalid and m.upNextBackground.visible
end function

function onKeyEvent(key as String, press as Boolean) as Boolean
    if not press then return false
    if upNextVisible()
        if key = "OK" or key = "play"
            playUpNext()
            return true
        else if key = "back"
            closePlayer()
            return true
        end if
    end if
    if m.player.visible and not m.playerMini
        if key = "up"
            switchSlot(-1)
            return true
        else if key = "down"
            switchSlot(1)
            return true
        else if key = "options"
            toggleSlotBar()
            return true
        end if
    end if
    if key <> "back" or not m.player.visible then return false
    if m.playerMini
        ' The panel only lets Back through at its top level, so Back there stops the mini player.
        closePlayer()
        return true
    end if
    state = m.player.state
    if m.currentChannel <> invalid and (state = "playing" or state = "paused" or state = "buffering")
        minimizePlayer()
    else
        closePlayer()
    end if
    return true
end function
