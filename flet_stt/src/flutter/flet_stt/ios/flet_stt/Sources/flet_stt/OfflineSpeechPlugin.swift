import Flutter
import Speech

public final class OfflineSpeechPlugin: NSObject, FlutterPlugin {
    public static func register(with registrar: FlutterPluginRegistrar) {
        let channel = FlutterMethodChannel(name: "flet_stt/offline", binaryMessenger: registrar.messenger())
        registrar.addMethodCallDelegate(OfflineSpeechPlugin(), channel: channel)
    }

    public func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
        switch call.method {
        case "status":
            let id = call.arguments as? String ?? ""
            let locale = id.isEmpty ? Locale.current : Locale(identifier: id)
            let recognizer = SFSpeechRecognizer(locale: locale)
            result(recognizer?.supportsOnDeviceRecognition == true ? "available" : "unavailable")
        case "download":
            result("unsupported")
        default:
            result(FlutterMethodNotImplemented)
        }
    }
}
