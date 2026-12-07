' MasterChief DevOps - WebView RSG channel
sub Main(args as Dynamic)
    screen = CreateObject("roSGScreen")
    port = CreateObject("roMessagePort")
    screen.setMessagePort(port)
    scene = screen.CreateScene("MainScene")
    screen.show()

    ' Send to TV: MasterChief launches the app (or sends ECP input) with contentId set to a stream URL.
    input = CreateObject("roInput")
    if input <> invalid then input.SetMessagePort(port)
    launchChannel = remoteChannelFromParams(args)
    if launchChannel <> invalid then scene.remoteChannel = launchChannel

    while true
        msg = wait(0, port)
        msgType = type(msg)
        if msgType = "roSGScreenEvent"
            if msg.isScreenClosed() then return
        else if msgType = "roInputEvent"
            if msg.IsInput()
                channel = remoteChannelFromParams(msg.GetInfo())
                if channel <> invalid then scene.remoteChannel = channel
            end if
        end if
    end while
end sub

function isTextValue(value as Dynamic) as Boolean
    valueType = type(value)
    return valueType = "String" or valueType = "roString"
end function

function remoteChannelFromParams(params as Dynamic) as Dynamic
    if type(params) <> "roAssociativeArray" then return invalid
    url = params.contentId
    if not isTextValue(url) then return invalid
    url = url.trim()
    lower = LCase(url)
    if Left(lower, 7) = "http%3a" or Left(lower, 8) = "https%3a"
        url = CreateObject("roUrlTransfer").Unescape(url)
        lower = LCase(url)
    end if
    if Left(lower, 7) <> "http://" and Left(lower, 8) <> "https://" then return invalid
    title = "Sent from MasterChief"
    if isTextValue(params.title) and params.title.trim() <> "" then title = params.title.trim()
    streamFormat = ""
    if isTextValue(params.format)
        requested = LCase(params.format.trim())
        for each allowed in ["hls", "mp2ts", "mp4", "mkv", "mov", "dash", "mp3"]
            if requested = allowed then streamFormat = allowed
        end for
    end if
    return {name: title, url: url, group: "Sent to TV", stream_format: streamFormat, http_headers: {}, use_default_playback: false}
end function
