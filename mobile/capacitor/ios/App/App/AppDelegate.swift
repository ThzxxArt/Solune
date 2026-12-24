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

/// Main view controller: registers the bundled Solune file-save plugin before the WebView loads.
@objc(MainViewController)
class MainViewController: CAPBridgeViewController {
    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(SoluneFilePlugin())
    }
}

/// Saves base64 downloads through the system Files export picker (no extra permissions required).
@objc(SoluneFilePlugin)
public class SoluneFilePlugin: CAPPlugin, CAPBridgedPlugin, UIDocumentPickerDelegate {
    public let identifier = "SoluneFilePlugin"
    public let jsName = "SoluneFile"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "save", returnType: CAPPluginReturnPromise)
    ]

    private var pendingCall: CAPPluginCall?
    private var temporaryDirectory: URL?

    @objc func save(_ call: CAPPluginCall) {
        if pendingCall != nil {
            call.reject("Another save is already in progress")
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
        DispatchQueue.main.async {
            guard let presenter = self.bridge?.viewController else {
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
            presenter.present(picker, animated: true)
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
        if let directory = temporaryDirectory {
            try? FileManager.default.removeItem(at: directory)
        }
        temporaryDirectory = nil
        let call = pendingCall
        pendingCall = nil
        call?.resolve(["saved": saved])
    }

    public func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        finish(saved: true)
    }

    public func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
        finish(saved: false)
    }
}
