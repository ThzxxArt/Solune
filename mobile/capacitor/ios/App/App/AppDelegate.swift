import AVFoundation
import Capacitor
import UIKit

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
    override func viewDidLoad() {
        super.viewDidLoad()
        // Allow the standard iOS back/forward swipe gesture inside the app WebView.
        webView?.allowsBackForwardNavigationGestures = true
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
        return String(cleaned.prefix(120))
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
        CAPPluginMethod(name: "openExternal", returnType: CAPPluginReturnPromise)
    ]

    @objc func openExternal(_ call: CAPPluginCall) {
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
}
