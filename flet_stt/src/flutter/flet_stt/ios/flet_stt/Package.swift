// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "flet_stt",
    platforms: [.iOS(.v13)],
    products: [.library(name: "flet-stt", targets: ["flet_stt"])],
    dependencies: [.package(name: "FlutterFramework", path: "../FlutterFramework")],
    targets: [.target(name: "flet_stt", dependencies: [
        .product(name: "FlutterFramework", package: "FlutterFramework")
    ])]
)
