import ARKit
import SceneKit
import SwiftUI

@main
struct RobotReconstructionCaptureApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

/// Minimal research capture UI: status, Start/Stop, counters, export.
struct ContentView: View {
    @StateObject private var controller = CaptureController()
    @State private var exportItem: ExportItem?

    var body: some View {
        ZStack(alignment: .bottom) {
            if controller.lidarSupported {
                ARPreview(session: controller.session).ignoresSafeArea()
            } else {
                Color.black.ignoresSafeArea()
            }
            VStack(alignment: .leading, spacing: 8) {
                statusPanel
                if let hint = controller.hint {
                    Text(hint).font(.footnote.bold()).foregroundStyle(.yellow)
                }
                controls
            }
            .padding()
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))
            .padding()
        }
        .onAppear { controller.onAppear() }
        .sheet(item: $exportItem) { item in
            ActivitySheet(items: [item.url])
        }
    }

    private var statusPanel: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label(
                controller.lidarSupported ? "LiDAR scene depth supported" : "LiDAR scene depth NOT supported",
                systemImage: controller.lidarSupported ? "checkmark.circle.fill" : "xmark.octagon.fill"
            )
            .foregroundStyle(controller.lidarSupported ? .green : .red)
            if controller.lidarSupported {
                HStack {
                    Circle().fill(controller.trackingNormal ? .green : .orange).frame(width: 10, height: 10)
                    Text("Tracking: \(controller.trackingText)")
                }
                Text(String(format: "Elapsed %.1f s", controller.elapsed)).monospacedDigit()
                Text(
                    "Frames saved/queued \(controller.queuedFrames) · dropped \(controller.droppedFrames)"
                        + " · no-depth \(controller.skippedFrames)"
                )
                .monospacedDigit()
                Text(
                    "Writer backlog \(controller.writerBacklog)/\(CaptureSchema.writerQueueCapacity)"
                        + " · \(controller.freeSpaceText)"
                )
                .monospacedDigit()
            } else {
                Text("This device cannot provide sceneDepth + smoothedSceneDepth. Capture is disabled.")
            }
            if let error = controller.sessionError {
                Text(error).foregroundStyle(.red)
            } else if controller.lidarSupported && !controller.sessionRunning {
                Text("Waiting for camera frames (check camera permission)…")
            }
            phaseText
        }
        .font(.footnote)
    }

    @ViewBuilder
    private var phaseText: some View {
        switch controller.phase {
        case .finalizing:
            Text("Finalizing: writing files and checksums…")
        case .completed(let capture):
            VStack(alignment: .leading, spacing: 2) {
                Text(
                    "Saved \(capture.savedFrames) frames (dropped \(capture.droppedFrames),"
                        + " no-depth \(capture.skippedFrames))")
                Text(capture.url.lastPathComponent).lineLimit(1).truncationMode(.middle)
                Text("package sha256 \(capture.digest.prefix(16))…").monospaced()
                if let note = capture.note { Text(note).foregroundStyle(.orange) }
            }
        case .failed(let message):
            Text(message).foregroundStyle(.red)
        default:
            EmptyView()
        }
    }

    private var controls: some View {
        HStack {
            if controller.phase == .recording {
                Button(role: .destructive) {
                    controller.stop()
                } label: {
                    Label("Stop Capture", systemImage: "stop.circle.fill")
                }
                .buttonStyle(.borderedProminent)
            } else {
                Button {
                    controller.start()
                } label: {
                    Label("Start Capture", systemImage: "record.circle")
                }
                .buttonStyle(.borderedProminent)
                .disabled(!controller.canStart)
            }
            Spacer()
            if case .completed(let capture) = controller.phase {
                Button {
                    exportItem = ExportItem(url: capture.url)
                } label: {
                    Label("Export", systemImage: "square.and.arrow.up")
                }
                .buttonStyle(.bordered)
            }
        }
    }
}

struct ExportItem: Identifiable {
    let url: URL
    var id: URL { url }
}

/// Standard iOS share sheet for the finished package directory (AirDrop, Save to Files).
/// Only the user's choice sends data anywhere; nothing is uploaded automatically.
struct ActivitySheet: UIViewControllerRepresentable {
    let items: [Any]

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

/// Camera preview bound to the controller's single ARSession (never re-run here).
struct ARPreview: UIViewRepresentable {
    let session: ARSession

    func makeUIView(context: Context) -> ARSCNView {
        let view = ARSCNView(frame: .zero)
        view.session = session
        view.automaticallyUpdatesLighting = false
        view.rendersCameraGrain = false
        return view
    }

    func updateUIView(_ uiView: ARSCNView, context: Context) {}
}
