import AVFoundation
import Capacitor
import UIKit
import WebKit

private let soluneActiveServerKey = "solune.activeServerBase"

/// Validate/normalise a user-entered Solune server base URL (no query/fragment/credentials/dot segments).
private func soluneNormalizeServerUrl(_ raw: String?) -> String? {
    guard let raw = raw, raw.count <= 2048 else { return nil }
    let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !value.isEmpty, !value.contains(where: { $0.isWhitespace }) else { return nil }
    guard let components = URLComponents(string: value),
          let scheme = components.scheme?.lowercased(),
          scheme == "http" || scheme == "https",
          let host = components.host?.lowercased(), !host.isEmpty,
          components.user == nil, components.password == nil,
          components.query == nil, components.fragment == nil else {
        return nil
    }
    let segments = components.path.split(separator: "/", omittingEmptySubsequences: true)
    guard !segments.contains(where: { $0 == "." || $0 == ".." }) else { return nil }
    let port = components.port ?? (scheme == "https" ? 443 : 80)
    guard port >= 1, port <= 65535 else { return nil }
    var normalized = "\(scheme)://"
    normalized += host.contains(":") ? "[\(host)]" : host
    if (scheme == "http" && port != 80) || (scheme == "https" && port != 443) {
        normalized += ":\(port)"
    }
    let pathSegments = components.percentEncodedPath.split(separator: "/", omittingEmptySubsequences: true)
    if !pathSegments.isEmpty {
        normalized += "/" + pathSegments.joined(separator: "/")
    }
    return normalized
}

/// Reads WKWebView state on the main queue, as required by WebKit, from Capacitor's bridge queue.
private func soluneOnMain<T>(_ work: () -> T) -> T {
    if Thread.isMainThread { return work() }
    return DispatchQueue.main.sync(execute: work)
}

private func soluneIsLocalShellPage(_ url: URL?) -> Bool {
    guard let url = url else { return false }
    return url.scheme?.lowercased() == "capacitor" && url.host?.lowercased() == "localhost"
}

private func soluneOriginAndPath(_ url: URL?) -> (scheme: String, host: String, port: Int, path: String)? {
    guard let url = url, let components = URLComponents(url: url, resolvingAgainstBaseURL: false),
          let scheme = components.scheme?.lowercased(),
          let host = components.host?.lowercased(), !host.isEmpty else {
        return nil
    }
    let port = components.port ?? (scheme == "https" ? 443 : 80)
    return (scheme, host, port, components.path.isEmpty ? "/" : components.path)
}

/// Whether the current WebView page may call privileged native plugins.
private func solunePageAllowed(_ page: URL?, serverBase: String?) -> Bool {
    if soluneIsLocalShellPage(page) { return true }
    guard let pageOrigin = soluneOriginAndPath(page),
          let normalizedBase = soluneNormalizeServerUrl(serverBase),
          let baseURL = URL(string: normalizedBase),
          let baseOrigin = soluneOriginAndPath(baseURL) else {
        return false
    }
    guard pageOrigin.scheme == baseOrigin.scheme,
          pageOrigin.host == baseOrigin.host,
          pageOrigin.port == baseOrigin.port else {
        return false
    }
    let baseSegments = baseOrigin.path.split(separator: "/", omittingEmptySubsequences: true)
    if baseSegments.isEmpty { return true }
    let pageSegments = pageOrigin.path.split(separator: "/", omittingEmptySubsequences: true)
    guard pageSegments.count >= baseSegments.count else { return false }
    return Array(pageSegments.prefix(baseSegments.count)) == baseSegments
}

private func soluneCurrentServerBase() -> String? {
    return UserDefaults.standard.string(forKey: soluneActiveServerKey)
}

/// Locks top-level navigation to the bundled shell or the remembered Solune server origin;
/// external hosts open in the system browser instead of receiving the injected Capacitor bridge.
private final class SoluneNavigationGuard: NSObject, WKNavigationDelegate {
    var original: WKNavigationDelegate?

    private func forwardPolicy(
        _ webView: WKWebView,
        _ navigationAction: WKNavigationAction,
        _ decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        if let original = original {
            original.webView?(webView, decidePolicyFor: navigationAction, decisionHandler: decisionHandler)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        let url = navigationAction.request.url
        let isMainFrame = navigationAction.targetFrame?.isMainFrame ?? true
        if isMainFrame, let url = url, let scheme = url.scheme?.lowercased(),
           scheme == "http" || scheme == "https" {
            var active = soluneCurrentServerBase()
            if active == nil, let normalized = soluneNormalizeServerUrl(url.absoluteString) {
                // First remote navigation from the bundled shell (legacy/fallback): remember it.
                active = normalized
                UserDefaults.standard.set(normalized, forKey: soluneActiveServerKey)
            }
            if solunePageAllowed(url, serverBase: active) {
                webView.allowsBackForwardNavigationGestures = true
                forwardPolicy(webView, navigationAction, decisionHandler)
                return
            }
            if UIApplication.shared.applicationState == .active {
                UIApplication.shared.open(url, options: [:], completionHandler: nil)
            }
            decisionHandler(.cancel)
            return
        }
        if isMainFrame, soluneIsLocalShellPage(url) {
            webView.allowsBackForwardNavigationGestures = false
        }
        forwardPolicy(webView, navigationAction, decisionHandler)
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        original?.webView?(webView, didStartProvisionalNavigation: navigation)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        original?.webView?(webView, didFinish: navigation)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        original?.webView?(webView, didFail: navigation, withError: error)
    }

    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        original?.webView?(webView, didFailProvisionalNavigation: navigation, withError: error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        original?.webViewWebContentProcessDidTerminate?(webView)
    }

    override func responds(to aSelector: Selector!) -> Bool {
        if super.responds(to: aSelector) { return true }
        return original?.responds(to: aSelector) ?? false
    }

    override func forwardingTarget(for aSelector: Selector!) -> Any? {
        if let original = original, original.responds(to: aSelector) { return original }
        return super.forwardingTarget(for: aSelector)
    }
}

@UIApplicationMain
class AppDelegate: UIResponder, UIApplicationDelegate {

    var window: UIWindow?

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        // Allow background audio declared in Info.plist to mix into a media playback session.
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        return true
    }

    func applicationWillResignActive(_ application: UIApplication) {
        // Sent when the application is about to move from active to inactive state.
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        // Use this method to release shared resources, save user data, invalidate timers.
    }

    func applicationWillEnterForeground(_ application: UIApplication) {
        // Called as part of the transition from the background to the active state.
    }

    func applicationDidBecomeActive(_ application: UIApplication) {
        // Restart any tasks that were paused while the application was inactive.
    }

    func applicationWillTerminate(_ application: UIApplication) {
        // Called when the application is about to terminate.
    }

    func application(_ app: UIApplication, open url: URL, options: [UIApplication.OpenURLOptionsKey: Any] = [:]) -> Bool {
        return ApplicationDelegateProxy.shared.application(app, open: url, options: options)
    }

    func application(_ application: UIApplication, continue userActivity: NSUserActivity, restorationHandler: @escaping ([UIUserActivityRestoring]?) -> Void) -> Bool {
        return ApplicationDelegateProxy.shared.application(application, continue: userActivity, restorationHandler: restorationHandler)
    }

}

/// Main view controller: registers the bundled Solune native plugins before the WebView loads.
@objc(MainViewController)
class MainViewController: CAPBridgeViewController {
    private let navigationGuard = SoluneNavigationGuard()

    override func viewDidLoad() {
        super.viewDidLoad()
        // Allow the standard iOS back/forward swipe gesture inside the app WebView.
        webView?.allowsBackForwardNavigationGestures = true
        if let original = webView?.navigationDelegate {
            navigationGuard.original = original
            webView?.navigationDelegate = navigationGuard
        }
    }

    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(SoluneFilePlugin())
        bridge?.registerPluginInstance(SoluneLinkPlugin())
    }
}

/// Saves base64 downloads through the system Files export picker (no extra permissions required).
@objc(SoluneFilePlugin)
public class SoluneFilePlugin: CAPPlugin, CAPBridgedPlugin, UIDocumentPickerDelegate, UIAdaptivePresentationControllerDelegate {
    public let identifier = "SoluneFilePlugin"
    public let jsName = "SoluneFile"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "save", returnType: CAPPluginReturnPromise)
    ]

    private var pendingCall: CAPPluginCall?
    private var temporaryDirectory: URL?

    @objc func save(_ call: CAPPluginCall) {
        let pageUrl = soluneOnMain { self.webView?.url }
        guard solunePageAllowed(pageUrl, serverBase: soluneCurrentServerBase()) else {
            call.reject("Untrusted page origin")
            return
        }
        guard let filename = call.getString("filename"), let base64 = call.getString("base64") else {
            call.reject("Missing filename or data")
            return
        }
        guard base64.count <= 48 * 1024 * 1024 else {
            call.reject("File is too large")
            return
        }
        guard let data = Data(base64Encoded: base64), data.count > 0, data.count <= 32 * 1024 * 1024 else {
            call.reject("Invalid or empty file data")
            return
        }
        let safeName = sanitizeFilename(filename)
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("solune-export-\(UUID().uuidString)", isDirectory: true)
        let fileURL = directory.appendingPathComponent(safeName)
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            try? FileManager.default.removeItem(at: directory)
            call.reject("Unable to prepare file for saving")
            return
        }
        // All presentation state lives on the main queue; plugin calls arrive on Capacitor's bridge queue.
        DispatchQueue.main.async { [weak self] in
            guard let self = self else {
                try? FileManager.default.removeItem(at: directory)
                call.reject("Unable to present save dialog")
                return
            }
            guard self.pendingCall == nil else {
                try? FileManager.default.removeItem(at: directory)
                call.reject("Another save is already in progress")
                return
            }
            guard let presenter = self.bridge?.viewController,
                  presenter.presentedViewController == nil,
                  presenter.viewIfLoaded?.window != nil else {
                try? FileManager.default.removeItem(at: directory)
                call.reject("Unable to present save dialog")
                return
            }
            self.pendingCall = call
            self.temporaryDirectory = directory
            let picker: UIDocumentPickerViewController
            if #available(iOS 14.0, *) {
                picker = UIDocumentPickerViewController(forExporting: [fileURL], asCopy: true)
            } else {
                picker = UIDocumentPickerViewController(url: fileURL, in: .exportToService)
            }
            picker.delegate = self
            picker.presentationController?.delegate = self
            presenter.present(picker, animated: true) { [weak self] in
                guard let self = self else { return }
                picker.presentationController?.delegate = self
            }
        }
    }

    private func sanitizeFilename(_ raw: String) -> String {
        let invalid = CharacterSet(charactersIn: "/\\:*?\"<>|\0").union(.controlCharacters)
        var cleaned = raw.components(separatedBy: invalid).joined().trimmingCharacters(in: .whitespacesAndNewlines)
        while cleaned.hasPrefix(".") {
            cleaned.removeFirst()
        }
        while cleaned.hasSuffix(".") || cleaned.hasSuffix(" ") {
            cleaned.removeLast()
        }
        if cleaned.isEmpty {
            return "solune-download"
        }
        var truncated = String(cleaned.prefix(120))
        // Truncation can expose trailing dots/spaces again; strip them just like the raw name.
        while truncated.hasSuffix(".") || truncated.hasSuffix(" ") {
            truncated.removeLast()
        }
        return truncated.isEmpty ? "solune-download" : truncated
    }

    private func finish(saved: Bool) {
        guard let call = pendingCall else { return }
        pendingCall = nil
        if let directory = temporaryDirectory {
            try? FileManager.default.removeItem(at: directory)
        }
        temporaryDirectory = nil
        call.resolve(["saved": saved])
    }

    public func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        finish(saved: true)
    }

    public func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
        finish(saved: false)
    }

    public func presentationControllerDidDismiss(_ presentationController: UIPresentationController) {
        finish(saved: false)
    }
}

/// Opens validated external URLs (including mailto:/tel:) with the system handler on iOS.
@objc(SoluneLinkPlugin)
public class SoluneLinkPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "SoluneLinkPlugin"
    public let jsName = "SoluneLink"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "openExternal", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "setServer", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "clearServer", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "openSetup", returnType: CAPPluginReturnPromise)
    ]

    @objc func openExternal(_ call: CAPPluginCall) {
        let pageUrl = soluneOnMain { self.webView?.url }
        guard solunePageAllowed(pageUrl, serverBase: soluneCurrentServerBase()) else {
            call.reject("Untrusted page origin")
            return
        }
        guard let raw = call.getString("url")?.trimmingCharacters(in: .whitespacesAndNewlines),
              !raw.isEmpty,
              raw.count <= 4096,
              let url = URL(string: raw),
              let scheme = url.scheme?.lowercased(),
              ["http", "https", "mailto", "tel"].contains(scheme) else {
            call.reject("Unsupported URL")
            return
        }
        DispatchQueue.main.async {
            UIApplication.shared.open(url, options: [:]) { opened in
                if opened {
                    call.resolve(["opened": true])
                } else {
                    call.reject("Unable to open URL")
                }
            }
        }
    }

    /// Remember the user-selected server only when called from the bundled local shell page.
    @objc func setServer(_ call: CAPPluginCall) {
        let pageUrl = soluneOnMain { self.webView?.url }
        guard soluneIsLocalShellPage(pageUrl) else {
            call.reject("Untrusted page origin")
            return
        }
        guard let normalized = soluneNormalizeServerUrl(call.getString("url")) else {
            call.reject("Invalid server URL")
            return
        }
        UserDefaults.standard.set(normalized, forKey: soluneActiveServerKey)
        call.resolve(["ok": true])
    }

    /// Clear the remembered server only from the bundled local shell page.
    @objc func clearServer(_ call: CAPPluginCall) {
        let pageUrl = soluneOnMain { self.webView?.url }
        guard soluneIsLocalShellPage(pageUrl) else {
            call.reject("Untrusted page origin")
            return
        }
        UserDefaults.standard.removeObject(forKey: soluneActiveServerKey)
        call.resolve(["ok": true])
    }

    @objc func openSetup(_ call: CAPPluginCall) {
        let pageUrl = soluneOnMain { self.webView?.url }
        guard solunePageAllowed(pageUrl, serverBase: soluneCurrentServerBase()) else {
            call.reject("Untrusted page origin")
            return
        }
        UserDefaults.standard.removeObject(forKey: soluneActiveServerKey)
        DispatchQueue.main.async { [weak self] in
            guard let self = self, let webView = self.webView ?? self.bridge?.webView else {
                call.reject("WebView unavailable")
                return
            }
            let base = self.bridge?.config.localURL ?? URL(string: "capacitor://localhost/")!
            var components = URLComponents(url: base, resolvingAgainstBaseURL: false)
            components?.path = "/index.html"
            components?.query = "setup=1"
            components?.fragment = nil
            let target = components?.url ?? base
            webView.allowsBackForwardNavigationGestures = false
            webView.load(URLRequest(url: target))
            call.resolve(["ok": true])
        }
    }
}
