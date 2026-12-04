Sub Init()
    m.loginGroup = m.top.findNode("loginGroup")
    m.homeGroup = m.top.findNode("homeGroup")
    m.emailBtn = m.top.findNode("emailBtn")
    m.passBtn = m.top.findNode("passBtn")
    m.loginBtn = m.top.findNode("loginBtn")
    m.loginStatus = m.top.findNode("loginStatus")
    m.userLabel = m.top.findNode("userLabel")
    m.searchBtn = m.top.findNode("searchBtn")
    m.refreshBtn = m.top.findNode("refreshBtn")
    m.logoutBtn = m.top.findNode("logoutBtn")
    m.homeStatus = m.top.findNode("homeStatus")
    m.rowList = m.top.findNode("rowList")
    m.player = m.top.findNode("player")

    m.email = ""
    m.password = ""
    m.accessToken = ""
    m.refreshToken = ""
    m.searchTerm = ""
    m.dialogMode = ""

    m.emailBtn.ObserveField("buttonSelected", "OnEmailClicked")
    m.passBtn.ObserveField("buttonSelected", "OnPassClicked")
    m.loginBtn.ObserveField("buttonSelected", "OnLoginClicked")
    m.searchBtn.ObserveField("buttonSelected", "OnSearchClicked")
    m.refreshBtn.ObserveField("buttonSelected", "OnRefreshClicked")
    m.logoutBtn.ObserveField("buttonSelected", "OnLogoutClicked")
    m.rowList.ObserveField("rowItemSelected", "OnItemSelected")
    m.player.ObserveField("state", "OnPlayerState")

    LoadSavedSession()
    if m.accessToken <> "" or m.refreshToken <> ""
        ShowHome()
        StartCatalogLoad()
    else
        ShowLogin()
    end if
End Sub

Function Registry() as Object
    return CreateObject("roRegistrySection", "pluckplay")
End Function

Sub LoadSavedSession()
    reg = Registry()
    if reg.Exists("email") then m.email = reg.Read("email")
    if reg.Exists("accessToken") then m.accessToken = reg.Read("accessToken")
    if reg.Exists("refreshToken") then m.refreshToken = reg.Read("refreshToken")
End Sub

Sub SaveSession(email as String, accessTok as String, refreshTok as String)
    reg = Registry()
    reg.Write("email", email)
    reg.Write("accessToken", accessTok)
    reg.Write("refreshToken", refreshTok)
    reg.Flush()
End Sub

Sub ClearSavedSession()
    reg = Registry()
    reg.Delete("email")
    reg.Delete("accessToken")
    reg.Delete("refreshToken")
    reg.Flush()
End Sub

Sub ShowLogin()
    m.homeGroup.visible = false
    m.loginGroup.visible = true
    if m.email <> ""
        m.emailBtn.text = "E-mail: " + m.email
    else
        m.emailBtn.text = "E-mail: tocar para digitar"
    end if
    m.emailBtn.SetFocus(true)
End Sub

Sub ShowHome()
    m.loginGroup.visible = false
    m.homeGroup.visible = true
    m.userLabel.text = m.email
    m.rowList.SetFocus(true)
End Sub

Sub OpenKeyboard(mode as String, title as String, initialText as String, secure as Boolean)
    m.dialogMode = mode
    dlg = CreateObject("roSGNode", "StandardKeyboardDialog")
    dlg.title = title
    dlg.buttons = ["Confirmar", "Cancelar"]
    if initialText <> "" then dlg.text = initialText
    if secure and dlg.keyboard <> invalid
        dlg.keyboard.showText = false
    end if
    dlg.ObserveField("buttonSelected", "OnKeyboardButton")
    m.top.dialog = dlg
End Sub

Sub OnEmailClicked()
    OpenKeyboard("email", "Digite seu e-mail", m.email, false)
End Sub

Sub OnPassClicked()
    OpenKeyboard("password", "Digite sua senha", m.password, true)
End Sub

Sub OnSearchClicked()
    OpenKeyboard("search", "Buscar filme, série ou canal", m.searchTerm, false)
End Sub

Sub OnKeyboardButton()
    dlg = m.top.dialog
    if dlg = invalid then return
    idx = dlg.buttonSelected
    value = dlg.text
    m.top.dialog = invalid
    if idx = 0
        if m.dialogMode = "email"
            m.email = value.Trim()
            if m.email <> "" then m.emailBtn.text = "E-mail: " + m.email
            m.passBtn.SetFocus(true)
        else if m.dialogMode = "password"
            m.password = value
            if m.password <> "" then m.passBtn.text = "Senha: ••••••••"
            m.loginBtn.SetFocus(true)
        else if m.dialogMode = "search"
            m.searchTerm = value.Trim()
            if m.searchTerm <> ""
                m.searchBtn.text = "Busca: " + m.searchTerm
            else
                m.searchBtn.text = "Buscar"
            end if
            StartCatalogLoad()
        end if
    end if
End Sub

Sub OnLoginClicked()
    if m.email = "" or m.password = ""
        m.loginStatus.text = "Preencha seu e-mail e sua senha."
        return
    end if
    m.loginStatus.text = "Entrando…"
    m.apiTask = CreateObject("roSGNode", "ApiTask")
    m.apiTask.mode = "login"
    m.apiTask.email = m.email
    m.apiTask.password = m.password
    m.apiTask.ObserveField("result", "OnLoginResult")
    m.apiTask.control = "RUN"
End Sub

Sub OnLoginResult()
    res = m.apiTask.result
    if res = invalid or not res.ok
        if res <> invalid and res.error <> invalid
            m.loginStatus.text = res.error
        else
            m.loginStatus.text = "Falha ao entrar."
        end if
        return
    end if
    m.email = res.email
    m.accessToken = res.accessToken
    m.refreshToken = res.refreshToken
    m.loginStatus.text = ""
    SaveSession(m.email, m.accessToken, m.refreshToken)
    ShowHome()
    StartCatalogLoad()
End Sub

Sub OnRefreshClicked()
    m.searchTerm = ""
    m.searchBtn.text = "Buscar"
    StartCatalogLoad()
End Sub

Sub OnLogoutClicked()
    ClearSavedSession()
    m.accessToken = ""
    m.refreshToken = ""
    m.password = ""
    m.rowList.content = invalid
    m.passBtn.text = "Senha: tocar para digitar"
    ShowLogin()
End Sub

Sub StartCatalogLoad()
    m.homeStatus.text = "Carregando catálogo…"
    m.catTask = CreateObject("roSGNode", "ApiTask")
    m.catTask.mode = "loadCatalog"
    m.catTask.accessToken = m.accessToken
    m.catTask.refreshToken = m.refreshToken
    m.catTask.searchTerm = m.searchTerm
    m.catTask.ObserveField("result", "OnCatalogResult")
    m.catTask.control = "RUN"
End Sub

Sub OnCatalogResult()
    res = m.catTask.result
    if res = invalid or not res.ok
        if res <> invalid and res.authExpired = true
            ClearSavedSession()
            m.accessToken = ""
            m.refreshToken = ""
            m.loginStatus.text = res.error
            ShowLogin()
            return
        end if
        if res <> invalid and res.error <> invalid
            m.homeStatus.text = res.error
        else
            m.homeStatus.text = "Não foi possível carregar o catálogo."
        end if
        return
    end if
    if res.accessToken <> invalid and res.accessToken <> ""
        m.accessToken = res.accessToken
        m.refreshToken = res.refreshToken
        SaveSession(m.email, m.accessToken, m.refreshToken)
    end if
    m.rowList.content = m.catTask.catalogContent
    if res.rowCount = 0
        m.homeStatus.text = "Nenhum título encontrado."
    else
        m.homeStatus.text = ""
        m.rowList.SetFocus(true)
    end if
End Sub

Sub OnItemSelected()
    sel = m.rowList.rowItemSelected
    if sel = invalid or sel.Count() < 2 then return
    row = m.rowList.content.GetChild(sel[0])
    if row = invalid then return
    item = row.GetChild(sel[1])
    if item = invalid or item.url = "" then return

    videoContent = CreateObject("roSGNode", "ContentNode")
    videoContent.title = item.title
    videoContent.url = item.url
    videoContent.streamFormat = item.streamFormat
    m.player.content = videoContent
    m.player.visible = true
    m.player.control = "play"
    m.player.SetFocus(true)
End Sub

Sub OnPlayerState()
    if m.player.state = "error"
        m.player.control = "stop"
        m.player.visible = false
        m.homeStatus.text = "Formato ou link não suportado pelo player da Roku."
        m.rowList.SetFocus(true)
    else if m.player.state = "finished"
        m.player.visible = false
        m.rowList.SetFocus(true)
    end if
End Sub

Function OnKeyEvent(key as String, press as Boolean) as Boolean
    if not press then return false
    if m.player.visible
        if key = "back"
            m.player.control = "stop"
            m.player.visible = false
            m.rowList.SetFocus(true)
            return true
        end if
        return false
    end if

    if m.loginGroup.visible
        if key = "down"
            if m.emailBtn.HasFocus()
                m.passBtn.SetFocus(true)
                return true
            else if m.passBtn.HasFocus()
                m.loginBtn.SetFocus(true)
                return true
            end if
        else if key = "up"
            if m.loginBtn.HasFocus()
                m.passBtn.SetFocus(true)
                return true
            else if m.passBtn.HasFocus()
                m.emailBtn.SetFocus(true)
                return true
            end if
        end if
    else if m.homeGroup.visible
        if key = "up" and m.rowList.HasFocus()
            focused = m.rowList.rowItemFocused
            if focused = invalid or focused.Count() = 0 or focused[0] = 0
                m.searchBtn.SetFocus(true)
                return true
            end if
        else if key = "down" and (m.searchBtn.HasFocus() or m.refreshBtn.HasFocus() or m.logoutBtn.HasFocus())
            if m.rowList.content <> invalid and m.rowList.content.GetChildCount() > 0
                m.rowList.SetFocus(true)
                return true
            end if
        else if key = "right"
            if m.searchBtn.HasFocus() then m.refreshBtn.SetFocus(true) : return true
            if m.refreshBtn.HasFocus() then m.logoutBtn.SetFocus(true) : return true
        else if key = "left"
            if m.logoutBtn.HasFocus() then m.refreshBtn.SetFocus(true) : return true
            if m.refreshBtn.HasFocus() then m.searchBtn.SetFocus(true) : return true
        end if
    end if
    return false
End Function
