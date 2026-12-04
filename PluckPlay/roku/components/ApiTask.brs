Sub Init()
    m.top.functionName = "Execute"
End Sub

Sub Execute()
    cfg = GetPluckConfig()
    mode = m.top.mode
    if mode = "login"
        m.top.result = DoPasswordLogin(cfg, m.top.email, m.top.password)
    else if mode = "loadCatalog"
        DoLoadCatalog(cfg)
    end if
End Sub

Function CreateHttpsRequest(url as String) as Object
    req = CreateObject("roUrlTransfer")
    req.SetUrl(url)
    req.SetCertificatesFile("common:/certs/ca-bundle.crt")
    req.InitClientCertificates()
    req.EnableEncodings(true)
    req.RetainBodyOnError(true)
    return req
End Function

Function HttpPostJson(url as String, headers as Object, payload as Object) as Object
    req = CreateHttpsRequest(url)
    for each k in headers
        req.AddHeader(k, headers[k])
    end for
    req.AddHeader("Content-Type", "application/json")
    port = CreateObject("roMessagePort")
    req.SetMessagePort(port)
    body = FormatJson(payload)
    if req.AsyncPostFromString(body)
        msg = wait(15000, port)
        if type(msg) = "roUrlEvent"
            return { code: msg.GetResponseCode(), text: msg.GetString() }
        end if
    end if
    return { code: 0, text: "" }
End Function

Function HttpGetText(url as String, headers as Object, timeoutMs = 20000 as Integer) as Object
    req = CreateHttpsRequest(url)
    req.SetRequest("GET")
    for each k in headers
        req.AddHeader(k, headers[k])
    end for
    port = CreateObject("roMessagePort")
    req.SetMessagePort(port)
    if req.AsyncGetToString()
        msg = wait(timeoutMs, port)
        if type(msg) = "roUrlEvent"
            return { code: msg.GetResponseCode(), text: msg.GetString() }
        end if
    end if
    return { code: 0, text: "" }
End Function

Function DoPasswordLogin(cfg as Object, email as String, password as String) as Object
    if cfg.supabaseKey = "" or cfg.supabaseKey.Instr("__PLUCKPLAY") = 0
        return { ok: false, error: "Chave do Supabase não configurada no pacote." }
    end if
    res = HttpPostJson(cfg.supabaseOrigin + "/auth/v1/token?grant_type=password", {
        "apikey": cfg.supabaseKey
    }, {
        "email": email.Trim(),
        "password": password
    })
    if res.code < 200 or res.code >= 300
        return { ok: false, error: "E-mail ou senha incorretos (" + res.code.ToStr() + ")." }
    end if
    data = ParseJson(res.text)
    if data = invalid or data.access_token = invalid or data.refresh_token = invalid
        return { ok: false, error: "Resposta inválida do servidor." }
    end if
    userEmail = email.Trim()
    if data.user <> invalid and data.user.email <> invalid and data.user.email <> ""
        userEmail = data.user.email
    end if
    return {
        ok: true,
        accessToken: data.access_token,
        refreshToken: data.refresh_token,
        email: userEmail
    }
End Function

Function DoRefresh(cfg as Object, refreshTok as String) as Object
    res = HttpPostJson(cfg.supabaseOrigin + "/auth/v1/token?grant_type=refresh_token", {
        "apikey": cfg.supabaseKey
    }, {
        "refresh_token": refreshTok
    })
    if res.code < 200 or res.code >= 300 then return invalid
    data = ParseJson(res.text)
    if data = invalid or data.access_token = invalid or data.refresh_token = invalid then return invalid
    return {
        accessToken: data.access_token,
        refreshToken: data.refresh_token
    }
End Function

Sub DoLoadCatalog(cfg as Object)
    token = m.top.accessToken
    refreshTok = m.top.refreshToken
    if refreshTok <> ""
        refreshed = DoRefresh(cfg, refreshTok)
        if refreshed <> invalid
            token = refreshed.accessToken
            refreshTok = refreshed.refreshToken
        end if
    end if
    if token = ""
        m.top.result = { ok: false, authExpired: true, error: "Sessão expirada. Entre novamente." }
        return
    end if

    cfgRes = HttpGetText(cfg.supabaseOrigin + "/rest/v1/pluckplay_config?key=eq.catalog_url&select=value&limit=1", {
        "Accept": "application/json",
        "apikey": cfg.supabaseKey,
        "Authorization": "Bearer " + token
    })
    if cfgRes.code = 401 or cfgRes.code = 403
        m.top.result = { ok: false, authExpired: true, error: "Sessão expirada. Entre novamente." }
        return
    end if
    if cfgRes.code < 200 or cfgRes.code >= 300
        m.top.result = { ok: false, error: "Não foi possível ler a configuração do catálogo." }
        return
    end if
    rows = ParseJson(cfgRes.text)
    if rows = invalid or rows.Count() = 0 or rows[0].value = invalid or rows[0].value = ""
        m.top.result = { ok: false, error: "Nenhuma URL M3U configurada no Supabase (pluckplay_config)." }
        return
    end if

    catalogUrl = rows[0].value.Trim()
    m3uRes = HttpGetText(catalogUrl, { "User-Agent": "PluckPlay-Roku/2.0" }, 35000)
    if m3uRes.code < 200 or m3uRes.code >= 300 or m3uRes.text = ""
        m.top.result = { ok: false, error: "Falha ao baixar a lista M3U (" + m3uRes.code.ToStr() + ")." }
        return
    end if

    root = BuildCatalogRows(m3uRes.text, m.top.searchTerm)
    m.top.catalogContent = root
    m.top.result = {
        ok: true,
        accessToken: token,
        refreshToken: refreshTok,
        rowCount: root.GetChildCount()
    }
End Sub

Function ExtractAttr(line as String, attr as String) as String
    needle = attr + "="""
    idx = line.Instr(needle)
    if idx < 0 then return ""
    startPos = idx + needle.Len()
    endPos = line.Instr(startPos, """")
    if endPos < 0 then return ""
    return line.Mid(startPos, endPos - startPos).Trim()
End Function

Function BuildCatalogRows(m3uText as String, filterTerm as String) as Object
    root = CreateObject("roSGNode", "ContentNode")
    lines = m3uText.Split(Chr(10))
    needle = LCase(filterTerm.Trim())

    groups = {}
    groupOrder = []
    currentTitle = ""
    currentGroup = "Catálogo"
    currentLogo = ""
    totalItems = 0

    for each rawLine in lines
        line = rawLine.Trim()
        if line = "" then continue for
        if line.Left(7) = "#EXTINF"
            currentGroup = ExtractAttr(line, "group-title")
            if currentGroup = "" then currentGroup = "Catálogo"
            currentLogo = ExtractAttr(line, "tvg-logo")
            comma = line.Instr(",")
            if comma >= 0
                currentTitle = line.Mid(comma + 1).Trim()
            else
                currentTitle = "Sem título"
            end if
        else if line.Left(1) <> "#"
            if line.Left(4) = "http"
                if needle = "" or LCase(currentTitle).Instr(needle) >= 0 or LCase(currentGroup).Instr(needle) >= 0
                    if not groups.DoesExist(currentGroup)
                        if groupOrder.Count() >= 18 then continue for
                        groups[currentGroup] = []
                        groupOrder.Push(currentGroup)
                    end if
                    if groups[currentGroup].Count() < 36
                        groups[currentGroup].Push({
                            title: currentTitle,
                            url: line,
                            logo: currentLogo,
                            group: currentGroup
                        })
                        totalItems = totalItems + 1
                    end if
                end if
            end if
            currentTitle = ""
            currentGroup = "Catálogo"
            currentLogo = ""
            if totalItems >= 500 then exit for
        end if
    end for

    for each gName in groupOrder
        row = root.CreateChild("ContentNode")
        row.title = gName
        for each entry in groups[gName]
            item = row.CreateChild("ContentNode")
            item.title = entry.title
            item.url = entry.url
            if entry.logo <> "" then item.hdPosterUrl = entry.logo
            if LCase(entry.url).Instr(".m3u8") >= 0
                item.streamFormat = "hls"
            else if LCase(entry.url).Instr(".mpd") >= 0
                item.streamFormat = "dash"
            else
                item.streamFormat = "mp4"
            end if
        end for
    end for

    return root
End Function
