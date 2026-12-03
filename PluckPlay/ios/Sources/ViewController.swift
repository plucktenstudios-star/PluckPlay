import AVFoundation
import AVKit
import UIKit
import WebKit

private final class BundleSchemeHandler: NSObject, WKURLSchemeHandler {
    func webView(_ webView: WKWebView, start urlSchemeTask: WKURLSchemeTask) {
        guard let url = urlSchemeTask.request.url else {
            urlSchemeTask.didFailWithError(NSError(domain: "PluckPlay", code: 404))
            return
        }
        var rel = url.path
        if rel.isEmpty || rel == "/" { rel = "/index.html" }
        let trimmed = rel.hasPrefix("/") ? String(rel.dropFirst()) : rel
        guard let wwwRoot = Bundle.main.resourceURL?.appendingPathComponent("www") else {
            urlSchemeTask.didFailWithError(NSError(domain: "PluckPlay", code: 404))
            return
        }
        let fileURL = wwwRoot.appendingPathComponent(trimmed)
        guard let data = try? Data(contentsOf: fileURL) else {
            urlSchemeTask.didFailWithError(NSError(domain: "PluckPlay", code: 404))
            return
        }
        let mime = mimeType(for: fileURL.pathExtension.lowercased())
        let response = HTTPURLResponse(
            url: url,
            statusCode: 200,
            httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": mime, "Content-Length": "\(data.count)"]
        )!
        urlSchemeTask.didReceive(response)
        urlSchemeTask.didReceive(data)
        urlSchemeTask.didFinish()
    }

    func webView(_ webView: WKWebView, stop urlSchemeTask: WKURLSchemeTask) {}

    private func mimeType(for ext: String) -> String {
        switch ext {
        case "html": return "text/html; charset=utf-8"
        case "js", "mjs": return "application/javascript; charset=utf-8"
        case "css": return "text/css; charset=utf-8"
        case "svg": return "image/svg+xml"
        case "png": return "image/png"
        case "jpg", "jpeg": return "image/jpeg"
        case "webp": return "image/webp"
        case "woff2": return "font/woff2"
        case "ttf": return "font/ttf"
        case "json": return "application/json"
        case "mp4": return "video/mp4"
        default: return "application/octet-stream"
        }
    }
}

final class ViewController: UIViewController, WKScriptMessageHandler {
    private var webView: WKWebView!
    private var currentStreamId: String?
    private var currentPlayer: AVPlayer?

    override var preferredStatusBarStyle: UIStatusBarStyle { .lightContent }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 9/255, green: 9/255, blue: 11/255, alpha: 1)

        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        try? AVAudioSession.sharedInstance().setActive(true)

        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.setURLSchemeHandler(BundleSchemeHandler(), forURLScheme: "pluck")
        config.userContentController.add(self, name: "pluckPlay")
        config.userContentController.add(self, name: "pluckFetch")

        webView = WKWebView(frame: view.bounds, configuration: config)
        webView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        webView.isOpaque = false
        webView.backgroundColor = view.backgroundColor
        webView.scrollView.backgroundColor = view.backgroundColor
        view.addSubview(webView)

        if let url = URL(string: "pluck://app/index.html") {
            webView.load(URLRequest(url: url))
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any] else { return }

        if message.name == "pluckFetch" {
            let reqId = body["id"] as? String ?? ""
            let urlStr = body["url"] as? String ?? ""
            handleFetch(id: reqId, urlString: urlStr)
            return
        }

        if message.name == "pluckPlay" {
            let streamId = body["id"] as? String ?? ""
            let urlStr = body["url"] as? String ?? ""
            let live = body["live"] as? Bool ?? false
            let positionMs = body["position"] as? Double ?? 0
            openNativePlayer(id: streamId, urlString: urlStr, live: live, positionMs: positionMs)
        }
    }

    private func handleFetch(id: String, urlString: String) {
        guard let url = URL(string: urlString) else {
            dispatchFetchResult(id: id, text: nil, error: "Link inválido.")
            return
        }
        URLSession.shared.dataTask(with: url) { [weak self] data, response, error in
            if let error = error {
                self?.dispatchFetchResult(id: id, text: nil, error: error.localizedDescription)
                return
            }
            if let http = response as? HTTPURLResponse, http.statusCode >= 400 {
                self?.dispatchFetchResult(id: id, text: nil, error: "Erro HTTP \(http.statusCode)")
                return
            }
            let text = data.flatMap { String(data: $0, encoding: .utf8) ?? String(data: $0, encoding: .isoLatin1) } ?? ""
            self?.dispatchFetchResult(id: id, text: text, error: nil)
        }.resume()
    }

    private func dispatchFetchResult(id: String, text: String?, error: String?) {
        var payload: [String: Any] = ["id": id]
        if let text = text { payload["text"] = text }
        if let error = error { payload["error"] = error }
        guard let jsonData = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: jsonData, encoding: .utf8) else { return }
        DispatchQueue.main.async {
            self.webView.evaluateJavaScript("window.dispatchEvent(new CustomEvent('pluckplay:ios-fetch',{detail:\(json)}))")
        }
    }

    private func openNativePlayer(id: String, urlString: String, live: Bool, positionMs: Double) {
        guard let url = URL(string: urlString) else { return }
        currentStreamId = id
        let player = AVPlayer(url: url)
        currentPlayer = player
        if !live && positionMs > 5000 {
            let target = CMTime(seconds: positionMs / 1000.0, preferredTimescale: 1000)
            player.seek(to: target)
        }
        let vc = PlayerContainerController()
        vc.player = player
        vc.onDismiss = { [weak self] in
            self?.reportProgress(id: id, player: player)
            self?.currentPlayer = nil
        }
        present(vc, animated: true) {
            player.play()
        }
    }

    private func reportProgress(id: String, player: AVPlayer) {
        let posSec = CMTimeGetSeconds(player.currentTime())
        let durSec = player.currentItem.map { CMTimeGetSeconds($0.duration) } ?? 0
        guard posSec.isFinite, durSec.isFinite, durSec > 0 else { return }
        let payload: [String: Any] = [
            "id": id,
            "position": posSec * 1000.0,
            "duration": durSec * 1000.0,
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else { return }
        DispatchQueue.main.async {
            self.webView.evaluateJavaScript("window.dispatchEvent(new CustomEvent('pluckplay:ios-progress',{detail:\(json)}))")
        }
    }
}

private final class PlayerContainerController: AVPlayerViewController {
    var onDismiss: (() -> Void)?

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        if isBeingDismissed {
            player?.pause()
            onDismiss?()
        }
    }
}
