Sub OnContentChanged()
    item = m.top.itemContent
    if item = invalid then return
    poster = m.top.findNode("poster")
    label = m.top.findNode("titleLabel")
    if item.hdPosterUrl <> invalid and item.hdPosterUrl <> ""
        poster.uri = item.hdPosterUrl
    else
        poster.uri = "pkg:/images/icon_hd.png"
    end if
    label.text = item.title
End Sub
