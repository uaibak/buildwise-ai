import Cocoa
import FlutterMacOS

class MainFlutterWindow: NSWindow {
  override func awakeFromNib() {
    let flutterViewController = FlutterViewController()
    self.contentViewController = flutterViewController

    // Phone-sized preview window (iPhone 16 Pro Max logical points) for normal-user QA.
    let previewSize = NSSize(width: 430, height: 932)
    let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
    let origin = NSPoint(
      x: screenFrame.midX - previewSize.width / 2,
      y: screenFrame.midY - previewSize.height / 2
    )
    self.setFrame(NSRect(origin: origin, size: previewSize), display: true)
    self.title = "BuildWise AI — Mobile Preview"
    self.minSize = NSSize(width: 360, height: 640)

    RegisterGeneratedPlugins(registry: flutterViewController)

    super.awakeFromNib()
  }
}
