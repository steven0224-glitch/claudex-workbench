import SwiftUI
import AppKit
import ImageIO

private let conversationKinds: Set<String> = ["message", "review", "failure", "subagent"]

private struct NativeMotionPausedKey: EnvironmentKey { static let defaultValue = false }
extension EnvironmentValues {
    var nativeMotionPaused: Bool {
        get { self[NativeMotionPausedKey.self] }
        set { self[NativeMotionPausedKey.self] = newValue }
    }
}
func nativeChatMotionEnabled(active: Bool, visible: Bool, sceneActive: Bool, reduceMotion: Bool, paused: Bool) -> Bool {
    active && visible && sceneActive && !reduceMotion && !paused
}

func nativeChatEventID(_ event: JSONValue) -> String {
    if !event["id"].isNull { return "event:" + (event["id"].string.isEmpty ? String(event["id"].int) : event["id"].string) }
    // Legacy events have no server ID. Their immutable envelope is the fallback, never their text.
    return "legacy:\(event["at"].double):\(event["kind"].string):\(event["actor"].string):\(event["subagent_id"].string)"
}

func nativeChatActiveActor(job: JSONValue, events: [JSONValue]) -> String? {
    guard job["status"].string == "running",
          let actor = events.last(where: { $0["kind"].string == "execution" && $0["subagent_id"].string.isEmpty })?["actor"].string,
          ["claude", "codex"].contains(actor) else { return nil }
    return actor
}

func nativeChatNewIDs(previous: [JSONValue], current: [JSONValue]) -> Set<String> {
    guard let last = previous.map({ $0["id"].int }).max(), last > 0 else { return [] }
    let known = Set(previous.map(nativeChatEventID))
    return Set(current.filter { $0["id"].int > last && conversationKinds.contains($0["kind"].string) && !known.contains(nativeChatEventID($0)) }.map(nativeChatEventID))
}

private struct ChatModel: Equatable {
    var configured = "", observed = "", effort = ""
    var id: String { observed.isEmpty ? configured : observed }
    var source: String { !observed.isEmpty ? "실행 확인" : !configured.isEmpty ? "설정 모델 · 실행 미확인" : "실행 모델 미확인" }
}

private func chatParticipantModelLabel(_ id: String, actor: String) -> String {
    guard actor == "claude" else { return id }
    let name = id.replacingOccurrences(of: "^claude-", with: "", options: .regularExpression)
    // Versionless CLI aliases use the Workbench display versions; execution IDs stay unchanged.
    if let alias = ["fable": "fable-5.1", "opus": "opus-5.5", "sonnet": "sonnet-5.5"][name] { return alias }
    return name.replacingOccurrences(of: "^(fable|opus|sonnet|haiku)-(\\d+)-(\\d+)(.*)$", with: "$1-$2.$3$4", options: .regularExpression)
}

private struct ChatModelKey: Hashable {
    let actor: String
    let subagent: String
}

private func chatInitialModel(job: JSONValue, actor: String, subagent: String) -> ChatModel {
    subagent.isEmpty ? ChatModel(configured: job["execution"][actor]["model"].string, effort: job["execution"][actor]["effort"].string) : ChatModel()
}

private func chatUpdateModel(_ model: inout ChatModel, event: JSONValue) {
    let kind = event["kind"].string
    if kind == "execution" || (kind == "subagent" && event["state"].string == "started") {
        model.configured = event["model"].string; model.observed = ""
        if !event["effort"].string.isEmpty { model.effort = event["effort"].string }
    } else if ["session", "message", "review"].contains(kind) {
        let reported = ([event["model"].string] + event["observed_models"].array.map(\.string)).filter { !$0.isEmpty }
        if let observed = reported.last { model.observed = observed }
    }
}

private func chatModel(job: JSONValue, events: [JSONValue], actor: String, subagent: String = "") -> ChatModel {
    var model = chatInitialModel(job: job, actor: actor, subagent: subagent)
    for event in events where event["actor"].string == actor && event["subagent_id"].string == subagent {
        chatUpdateModel(&model, event: event)
    }
    return model
}

private func chatActorName(_ actor: String) -> String {
    ["claude": "Claude", "codex": "Codex", "user": "나", "host": "Workbench"][actor] ?? (actor.isEmpty ? "Workbench" : actor)
}

@MainActor
private enum ChatBrandImages {
    static let claude = image("claude-static", "svg")
    static let codex: NSImage? = { let icon = image("codex-static", "svg"); icon?.isTemplate = true; return icon }()
    static let brand = image("workbench-brand", "svg")
    static let claudeFrames: [(image: CGImage, end: Double)] = {
        guard let url = Bundle.main.url(forResource: "claude-working", withExtension: "webp"),
              let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return [] }
        var elapsed = 0.0
        return (0..<CGImageSourceGetCount(source)).compactMap { index in
            guard let image = CGImageSourceCreateImageAtIndex(source, index, nil) else { return nil }
            let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [String: Any]
            let webp = properties?["{WebP}"] as? [String: Any]
            elapsed += (webp?["UnclampedDelayTime"] as? Double) ?? (webp?["DelayTime"] as? Double) ?? 0.1
            return (image, elapsed)
        }
    }()
    private static func image(_ name: String, _ ext: String) -> NSImage? {
        Bundle.main.url(forResource: name, withExtension: ext).flatMap(NSImage.init(contentsOf:))
    }
}

@MainActor
struct NativeBrandAvatar: View {
    let actor: String
    var active = false
    var size: CGFloat = 30
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.nativeMotionPaused) private var motionPaused
    @State private var visible = false
    private var animates: Bool { nativeChatMotionEnabled(active: active, visible: visible, sceneActive: true, reduceMotion: reduceMotion, paused: motionPaused) }
    var body: some View {
        Group {
            if animates && actor == "claude" && !ChatBrandImages.claudeFrames.isEmpty {
                TimelineView(.animation(minimumInterval: 1 / 32)) { timeline in
                    let frames = ChatBrandImages.claudeFrames
                    let elapsed = timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: frames.last!.end)
                    let frame = frames.first(where: { elapsed < $0.end }) ?? frames[0]
                    Image(decorative: frame.image, scale: 1).resizable().scaledToFit()
                }
            } else if animates && actor == "codex" {
                TimelineView(.animation(minimumInterval: 1 / 24)) { timeline in
                    NativeCodexStrands(time: timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 6) / 6)
                }
            } else if let image = actor == "claude" ? ChatBrandImages.claude : actor == "codex" ? ChatBrandImages.codex : actor == "host" ? ChatBrandImages.brand : nil {
                Image(nsImage: image).resizable().scaledToFit()
                    .foregroundStyle(.primary)
            } else {
                Image(systemName: actor == "user" ? "person.crop.circle.fill" : "bubble.left.and.bubble.right")
                    .resizable().scaledToFit().foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
        .background {
            if active && !reduceMotion && !motionPaused {
                ChatVisibilityObserver { visible = $0 }.onDisappear { visible = false }
            }
        }
        .accessibilityHidden(true)
    }
}

private struct NativeCodexStrands: View {
    let time: Double
    // The six paths, stroke width, rotation and 6s keyframes are from static/style.css.
    private var strand: Path {
        var p = Path()
        p.move(to: CGPoint(x: 8.95, y: 13.15)); p.addLine(to: CGPoint(x: 5.5, y: 11.15)); p.addLine(to: CGPoint(x: 5.5, y: 6.1))
        p.addCurve(to: CGPoint(x: 10.85, y: 0.8), control1: CGPoint(x: 5.5, y: 3.15), control2: CGPoint(x: 7.9, y: 0.8))
        p.addCurve(to: CGPoint(x: 15.15, y: 2.95), control1: CGPoint(x: 12.55, y: 0.8), control2: CGPoint(x: 14.15, y: 1.6))
        p.addLine(to: CGPoint(x: 8.95, y: 6.55)); p.closeSubpath(); return p
    }
    private func amount(_ index: Int) -> Double {
        let shift = Double(index) * 0.04
        let start = 0.12 + shift, gone = 0.22 + shift, returning = 0.51 + shift, full = 0.64 + shift
        if time <= start || time >= full { return 1 }
        if time >= gone && time <= returning { return 0 }
        let value = time < gone ? 1 - (time - start) / (gone - start) : (time - returning) / (full - returning)
        return value * value * (3 - 2 * value)
    }
    var body: some View {
        GeometryReader { geometry in
            ZStack {
                ForEach(0..<6) { index in
                    strand.trim(from: 0, to: amount(index))
                        .stroke(.primary, style: StrokeStyle(lineWidth: 1.55, lineCap: .round, lineJoin: .round))
                        .opacity(amount(index))
                        .rotationEffect(.degrees(Double(index) * 60), anchor: .center)
                }
            }.frame(width: 24, height: 24)
                .scaleEffect(geometry.size.width / 26, anchor: .topLeading)
                .offset(x: geometry.size.width / 26, y: geometry.size.height / 26)
        }
    }
}

// Native visibility notifications pause timelines when a window or scroll clipping hides the avatar.
@MainActor
private struct ChatVisibilityObserver: NSViewRepresentable {
    var change: (Bool) -> Void
    func makeNSView(context: Context) -> VisibilityView { let view = VisibilityView(); view.change = change; return view }
    func updateNSView(_ view: VisibilityView, context: Context) { view.change = change; view.check() }
    static func dismantleNSView(_ view: VisibilityView, coordinator: ()) { view.stopObserving() }
    final class VisibilityView: NSView {
        var change: ((Bool) -> Void)?
        private var observers: [NSObjectProtocol] = []
        private var last = false
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            stopObserving()
            guard window != nil else { check(); return }
            for name in [NSWindow.didChangeOcclusionStateNotification, NSWindow.didMiniaturizeNotification, NSWindow.didDeminiaturizeNotification, NSApplication.didBecomeActiveNotification, NSApplication.didResignActiveNotification] {
                observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.check() }
                })
            }
            if let clip = enclosingScrollView?.contentView {
                clip.postsBoundsChangedNotifications = true
                observers.append(NotificationCenter.default.addObserver(forName: NSView.boundsDidChangeNotification, object: clip, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.check() }
                })
            }
            check()
        }
        override func layout() { super.layout(); check() }
        func check() {
            let value = NSApp.isActive && window?.isVisible == true && window?.occlusionState.contains(.visible) == true && !isHiddenOrHasHiddenAncestor && !visibleRect.isEmpty
            guard value != last else { return }; last = value
            Task { @MainActor [weak self] in self?.change?(value) }
        }
        func stopObserving() { observers.forEach(NotificationCenter.default.removeObserver); observers.removeAll() }
    }
}

@MainActor
struct NativeConversationParticipantsView: View {
    let job: JSONValue
    let events: [JSONValue]
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.nativeMotionPaused) private var motionPaused
    @State private var handoff = false
    private var active: String? { nativeChatActiveActor(job: job, events: events) }
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { participant("claude"); participant("codex") }
            VStack(spacing: 6) { participant("claude"); participant("codex") }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onChange(of: active) { old, new in
            guard old != nil, new != nil, !reduceMotion, !motionPaused else { return }
            withAnimation(.easeOut(duration: 0.15)) { handoff = true }
            Task { @MainActor in try? await Task.sleep(for: .milliseconds(150)); withAnimation(.easeOut(duration: 0.15)) { handoff = false } }
        }
    }
    private func participant(_ actor: String) -> some View {
        let model = chatModel(job: job, events: events, actor: actor)
        return HStack(spacing: 8) {
            NativeBrandAvatar(actor: actor, active: active == actor, size: 24)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(chatActorName(actor)).font(.callout.weight(.semibold))
                    Text(job["lead"].string == actor ? "주 담당" : job["review"].string == "none" ? "필요 시 검토" : "독립 검토").foregroundStyle(.secondary)
                }
                Text(model.id.isEmpty ? "CLI 기본값 · 실행 미확인" : chatParticipantModelLabel(model.id, actor: actor) + " · " + model.source)
                    .foregroundStyle(.secondary).textSelection(.enabled).lineLimit(1)
                    .help("설정: " + (model.configured.isEmpty ? "CLI 기본값" : model.configured) + " · 실행: " + (model.observed.isEmpty ? "미확인" : model.observed))
            }.font(.caption)
            Spacer(minLength: 0)
            if active == actor { Text("작업 중").font(.caption).foregroundStyle(.tint) }
        }.padding(.horizontal, 10).padding(.vertical, 6).frame(maxWidth: .infinity, alignment: .leading)
            .background(active == actor ? Color.accentColor.opacity(handoff ? 0.16 : 0.055) : Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(active == actor ? Color.accentColor.opacity(0.35) : Color(nsColor: .separatorColor).opacity(0.4)))
    }
}

private struct ChatMarkdownBlock: Identifiable {
    let id: Int
    var text: AttributedString
    var prefix = ""
    var heading = 0
    var code = false
    var quote = false
}

@MainActor
private enum ChatMarkdownCache {
    final class Entry: NSObject {
        let blocks: [ChatMarkdownBlock]
        init(_ blocks: [ChatMarkdownBlock]) { self.blocks = blocks }
    }
    static let costLimit = 8 * 1024 * 1024
    static let entries: NSCache<NSString, Entry> = {
        let cache = NSCache<NSString, Entry>()
        cache.countLimit = 128
        cache.totalCostLimit = costLimit
        return cache
    }()
}

@MainActor
private func chatMarkdownBlocks(_ source: String) -> [ChatMarkdownBlock] {
    let key = source as NSString
    if let entry = ChatMarkdownCache.entries.object(forKey: key) { return entry.blocks }
    let blocks = chatParseMarkdownBlocks(source)
    // Cost is an estimate of retained source, attributed text and block metadata.
    let cost = source.utf8.count * 4 + blocks.count * 256
    if cost <= ChatMarkdownCache.costLimit {
        ChatMarkdownCache.entries.setObject(ChatMarkdownCache.Entry(blocks), forKey: key, cost: cost)
    }
    return blocks
}

private func chatParseMarkdownBlocks(_ source: String) -> [ChatMarkdownBlock] {
    guard let parsed = try? AttributedString(markdown: source, options: .init(interpretedSyntax: .full)) else {
        return [ChatMarkdownBlock(id: 0, text: AttributedString(source))]
    }
    var blocks: [ChatMarkdownBlock] = []
    for run in parsed.runs {
        let components = run.presentationIntent?.components ?? []
        let id = components.first?.identity ?? 0
        var fragment = AttributedString(parsed[run.range])
        if run.inlinePresentationIntent?.contains(.code) == true { fragment.font = .system(.body, design: .monospaced) }
        if blocks.last?.id == id { blocks[blocks.count - 1].text.append(fragment); continue }
        var block = ChatMarkdownBlock(id: id, text: fragment)
        let ordered = components.contains { if case .orderedList = $0.kind { return true }; return false }
        for component in components {
            switch component.kind {
            case .header(let level): block.heading = level
            case .codeBlock: block.code = true
            case .listItem(let ordinal): block.prefix = ordered ? "\(ordinal)." : "•"
            case .blockQuote: block.quote = true
            default: break
            }
        }
        blocks.append(block)
    }
    return blocks
}

private func chatMarkdownPreview(_ blocks: [ChatMarkdownBlock]) -> [ChatMarkdownBlock] {
    var shown: [ChatMarkdownBlock] = [], budget = 1400
    for var block in blocks.prefix(4) where budget > 0 {
        if block.text.characters.count > budget {
            let end = block.text.characters.index(block.text.startIndex, offsetBy: budget)
            block.text = AttributedString(block.text[..<end])
            block.text.append(AttributedString("…"))
        }
        budget -= block.text.characters.count
        shown.append(block)
    }
    return shown
}

// Compile once: String.range(.regularExpression) rebuilt this parser during scrolling.
private let chatDocumentPattern = try! NSRegularExpression(pattern: #"(?<!\\)\${1,2}[^$\n]+\${1,2}|\\\(|\\\[|(?m)^\s*\|?.*\|.*\n\s*\|?\s*:?-{3,}"#)
func nativeChatNeedsDocument(_ text: String) -> Bool {
    guard text.contains("$") || text.contains("|") || text.contains("\\") else { return false }
    return chatDocumentPattern.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
}

private func chatDocumentPreview(_ text: String) -> String? {
    var paragraphs: [String] = []
    for paragraph in text.components(separatedBy: "\n\n") where !paragraph.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
        guard !nativeChatNeedsDocument(paragraph), !paragraph.contains("|"), !paragraph.contains("```"), paragraph.count <= 500 else { break }
        paragraphs.append(paragraph)
        if paragraphs.count == 2 { break }
    }
    return paragraphs.isEmpty ? nil : paragraphs.joined(separator: "\n\n")
}

@MainActor
struct NativeMarkdown: View {
    let text: String
    var compact = false
    var body: some View {
        let blocks = chatMarkdownBlocks(text)
        let shown = compact ? chatMarkdownPreview(blocks) : blocks
        VStack(alignment: .leading, spacing: 9) {
            ForEach(shown) { block in
                HStack(alignment: .top, spacing: 9) {
                    if !block.prefix.isEmpty { Text(block.prefix).foregroundStyle(.secondary).frame(minWidth: 16, alignment: .trailing) }
                    if block.quote { Rectangle().fill(.secondary.opacity(0.4)).frame(width: 3) }
                    Text(block.text).font(block.code ? .system(.callout, design: .monospaced) : block.heading > 0 ? .system(size: block.heading == 1 ? 19 : 16, weight: .semibold) : .body)
                        .lineSpacing(4).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                        .padding(block.code ? 10 : 0)
                        .background(block.code ? Color(nsColor: .textBackgroundColor).opacity(0.6) : .clear, in: RoundedRectangle(cornerRadius: 6))
                }
            }
        }.fixedSize(horizontal: false, vertical: true)
            .environment(\.openURL, OpenURLAction { url in
                ["https", "http"].contains(url.scheme?.lowercased() ?? "") ? .systemAction : .discarded
            })
    }
}

private func chatContent(_ event: JSONValue) -> String {
    if event["kind"].string == "review" {
        let review = event["review"]
        var text = "**" + (["APPROVED":"검토 통과", "REVISE":"수정이 필요합니다", "BLOCKED":"확인이 필요합니다"][review["verdict"].string] ?? review["verdict"].string) + "**\n\n" + review["summary"].string
        for finding in review["findings"].array {
            text += "\n\n### " + (finding["title"].string.isEmpty ? finding["id"].string : finding["title"].string)
            text += "\n\n" + (finding["evidence"].string.isEmpty ? finding["message"].string : finding["evidence"].string)
            let fix = finding["fix"].string.isEmpty ? finding["suggested_fix"].string : finding["fix"].string
            if !fix.isEmpty { text += "\n\n**수정 제안**\n\n" + fix }
        }
        return text
    }
    let text = [event["text"].string, event["message"].string, event["error"].string].first { !$0.isEmpty } ?? ""
    if event["kind"].string != "subagent" { return text }
    let title = ["started":"맡은 작업", "completed":"분담 작업 결과", "failed":"분담 작업 확인 필요"][event["state"].string] ?? "분담 작업"
    return title + (event["reason"].string.isEmpty ? "" : " · " + event["reason"].string) + "\n\n" + text
}

private struct ChatRow: Identifiable {
    let event: JSONValue
    let model: ChatModel
    var continuation = false
    var id: String { nativeChatEventID(event) }
    var actor: String { event["actor"].string.isEmpty ? "host" : event["actor"].string }
    var group: String { actor + ":" + event["subagent_id"].string + ":" + model.id }
}

private func chatRows(job: JSONValue, events: [JSONValue]) -> [ChatRow] {
    var rows: [ChatRow] = []
    var models: [ChatModelKey: ChatModel] = [:]
    for event in events {
        let eventActor = event["actor"].string, subagent = event["subagent_id"].string
        let key = ChatModelKey(actor: eventActor, subagent: subagent)
        var model = models[key] ?? chatInitialModel(job: job, actor: eventActor, subagent: subagent)
        chatUpdateModel(&model, event: event)
        models[key] = model
        guard conversationKinds.contains(event["kind"].string) else { continue }
        let actor = eventActor.isEmpty ? "host" : eventActor
        // Empty actors display as host, but only explicit host events report its model.
        let rowModel = eventActor.isEmpty ? models[ChatModelKey(actor: actor, subagent: subagent)] ?? chatInitialModel(job: job, actor: actor, subagent: subagent) : model
        var row = ChatRow(event: event, model: rowModel)
        row.continuation = rows.last?.group == row.group
        rows.append(row)
    }
    return rows
}

@MainActor
private struct NativeChatBubble: View, Equatable {
    nonisolated static func == (lhs: Self, rhs: Self) -> Bool {
        lhs.actor == rhs.actor && lhs.model == rhs.model && lhs.event == rhs.event &&
        lhs.content == rhs.content && lhs.continuation == rhs.continuation && lhs.entering == rhs.entering
    }
    let actor: String
    let model: ChatModel
    let event: JSONValue
    let content: String
    var continuation = false
    var entering = false
    let document: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.nativeMotionPaused) private var motionPaused
    @State private var expanded = false
    @State private var raw = false
    @State private var appeared = false
    private var long: Bool { content.count > 1800 }
    private var subagent: String { event["subagent_id"].string }
    var body: some View {
        let complexDocument = nativeChatNeedsDocument(content)
        let needsDocument = long || complexDocument
        HStack(alignment: .top, spacing: 10) {
            if actor == "codex" { Spacer(minLength: 28) }
            if actor != "codex" { avatar }
            VStack(alignment: .leading, spacing: 9) {
                if !continuation {
                    HStack(alignment: .firstTextBaseline, spacing: 7) {
                        Text(chatActorName(actor)).font(.callout.weight(.semibold))
                        if !subagent.isEmpty { Label("하위 작업 · " + subagent, systemImage: "arrow.triangle.branch").font(.caption).foregroundStyle(.secondary) }
                        Spacer(minLength: 4)
                        if event["at"].double > 0 { Text(Date(timeIntervalSince1970: event["at"].double), style: .time).font(.caption2).foregroundStyle(.secondary) }
                    }
                    if !model.id.isEmpty { Text(model.id + " · " + model.source).font(.caption2).foregroundStyle(.secondary).textSelection(.enabled) }
                }
                if raw { Text(content).font(.system(.callout, design: .monospaced)).textSelection(.enabled) }
                else if complexDocument {
                    if let preview = chatDocumentPreview(content) { NativeMarkdown(text: preview) }
                    Label("표·수식이 포함된 문서", systemImage: "doc.richtext").font(.callout).foregroundStyle(.secondary)
                    Text("총 \(content.count)자 · 전체 문서에서 서식으로 읽을 수 있습니다.").font(.caption).foregroundStyle(.secondary)
                }
                else if long && !expanded {
                    // Fold by complete Markdown blocks; the entire raw message remains available.
                    NativeMarkdown(text: content, compact: true)
                    Text("긴 메시지 · 총 \(content.count)자").font(.caption).foregroundStyle(.secondary)
                } else { NativeMarkdown(text: content) }
                HStack(spacing: 10) {
                    if long && !complexDocument && !raw { Button(expanded ? "접기" : "전체 내용 읽기") { expanded.toggle() } }
                    if needsDocument { Button("전체 문서 읽기", action: document) }
                    Menu {
                        Button("원문 전체 복사") { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(content, forType: .string) }
                        Button(raw ? "서식으로 읽기" : "원문 전체 읽기") { raw.toggle(); expanded = true }
                        Button("문서 형식으로 읽기", action: document)
                        if event["kind"].string == "review" { Button("검토 데이터 복사") { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(event["review"].pretty, forType: .string) } }
                    } label: { Image(systemName: "ellipsis") }.menuStyle(.borderlessButton).fixedSize().accessibilityLabel("메시지 읽기와 복사")
                }.font(.caption).buttonStyle(.borderless)
            }.padding(16).frame(maxWidth: 700, alignment: .leading)
                .background(bubbleColor, in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Color(nsColor: .separatorColor).opacity(0.55)))
            if actor == "codex" { avatar }
            else { Spacer(minLength: actor == "claude" ? 28 : 0) }
        }
        .opacity(entering && !appeared && !reduceMotion && !motionPaused ? 0 : 1)
        .offset(y: entering && !appeared && !reduceMotion && !motionPaused ? 7 : 0)
        .onAppear {
            guard entering, !appeared, !reduceMotion, !motionPaused else { return }
            withAnimation(.easeOut(duration: 0.24)) { appeared = true }
        }
        .accessibilityElement(children: .contain).accessibilityLabel(chatActorName(actor) + (subagent.isEmpty ? " 답변" : " 하위 작업 답변"))
    }
    @ViewBuilder private var avatar: some View {
        if continuation { Color.clear.frame(width: 30, height: 1) }
        else { NativeBrandAvatar(actor: actor) }
    }
    private var bubbleColor: Color {
        actor == "codex" ? Color.accentColor.opacity(0.075) : actor == "user" ? Color(nsColor: .quaternaryLabelColor).opacity(0.5) : actor == "host" ? Color(nsColor: .controlBackgroundColor) : Color.orange.opacity(0.035)
    }
}

private struct ChatScrollMetrics: Equatable {
    let atBottom: Bool
    var containerSize: CGSize = .zero
}

private func chatKeepBottomOnResize(previous: ChatScrollMetrics, current: ChatScrollMetrics, restoring: Bool) -> Bool {
    previous.containerSize != current.containerSize && previous.atBottom && !restoring
}

private struct ChatReadingAnchor {
    let id: String
    let y: CGFloat
}

private func chatReadingAnchor(_ frames: [(String, CGRect)], viewportHeight: CGFloat) -> ChatReadingAnchor? {
    frames.filter { $0.1.height > 0 && $0.1.maxY > 0 && $0.1.minY < viewportHeight }
        .min(by: { $0.1.minY < $1.1.minY }).map { ChatReadingAnchor(id: $0.0, y: $0.1.minY) }
}

@MainActor
private final class ChatViewportAnchors {
    private final class Row { weak var view: ChatAnchorView?; init(_ view: ChatAnchorView) { self.view = view } }
    private var rows: [String: Row] = [:]
    private weak var clip: NSClipView?
    private var boundsObserver: NSObjectProtocol?
    private var frameObserver: NSObjectProtocol?
    private var inputMonitor: Any?
    private var requestAnchor: ChatReadingAnchor?
    private var requestOldest: Int?
    private var oldest: (() -> Int)?
    private var restoring: ChatReadingAnchor?
    private var followingEnd = false
    private var queued = false

    func register(_ view: ChatAnchorView) {
        rows[view.id] = Row(view)
        guard let content = view.enclosingScrollView?.contentView else { return }
        if clip !== content {
            if let boundsObserver { NotificationCenter.default.removeObserver(boundsObserver) }
            clip = content; content.postsBoundsChangedNotifications = true
            boundsObserver = NotificationCenter.default.addObserver(forName: NSView.boundsDidChangeNotification, object: content, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self else { return }
                    if let before = self.requestOldest, (self.oldest?() ?? before) >= before { self.requestAnchor = self.capture() }
                    self.queueCorrection()
                }
            }
        }
        if frameObserver == nil {
            frameObserver = NotificationCenter.default.addObserver(forName: NSView.frameDidChangeNotification, object: nil, queue: .main) { [weak self] note in
                guard let view = note.object as? ChatAnchorView else { return }
                MainActor.assumeIsolated {
                    if view.store === self { self?.queueCorrection() }
                }
            }
            inputMonitor = NSEvent.addLocalMonitorForEvents(matching: [.scrollWheel, .leftMouseDown, .keyDown]) { [weak self] event in
                MainActor.assumeIsolated { self?.restoring = nil; self?.followingEnd = false }
                return event
            }
        }
        queueCorrection()
    }
    func unregister(_ view: ChatAnchorView) {
        if rows[view.id]?.view === view { rows.removeValue(forKey: view.id) }
        rows = rows.filter { $0.value.view != nil }
        if rows.isEmpty {
            if let boundsObserver { NotificationCenter.default.removeObserver(boundsObserver) }
            if let frameObserver { NotificationCenter.default.removeObserver(frameObserver) }
            if let inputMonitor { NSEvent.removeMonitor(inputMonitor) }
            boundsObserver = nil; frameObserver = nil; inputMonitor = nil; clip = nil
        }
    }
    private func capture() -> ChatReadingAnchor? {
        guard let clip else { return nil }
        let frames = rows.compactMap { id, entry -> (String, CGRect)? in
            guard let view = entry.view, view.window != nil, !view.isHiddenOrHasHiddenAncestor else { return nil }
            return (id, view.convert(view.bounds, to: clip).offsetBy(dx: -clip.bounds.minX, dy: -clip.bounds.minY))
        }
        return chatReadingAnchor(frames, viewportHeight: clip.bounds.height)
    }
    func beginRequest(oldestID: Int, currentOldest: @escaping () -> Int) {
        followingEnd = false; restoring = nil; requestAnchor = capture(); requestOldest = oldestID; oldest = currentOldest
    }
    func finishRequest() -> ChatReadingAnchor? {
        let saved = requestAnchor
        requestAnchor = nil; requestOldest = nil; oldest = nil
        return saved
    }
    func restore(_ anchor: ChatReadingAnchor) { restoring = anchor; queueCorrection() }
    func followEnd() { restoring = nil; followingEnd = true; queueCorrection() }
    func cancel() { followingEnd = false; restoring = nil; requestAnchor = nil; requestOldest = nil; oldest = nil }
    func queueCorrection() {
        guard restoring != nil || followingEnd, !queued else { return }; queued = true
        Task { @MainActor [weak self] in
            guard let self else { return }; self.queued = false
            if self.followingEnd, let clip = self.clip, let scroll = clip.enclosingScrollView, let document = scroll.documentView {
                self.followingEnd = false
                let y = max(0, document.frame.height - clip.bounds.height)
                if abs(clip.bounds.minY - y) > 0.5 {
                    clip.scroll(to: NSPoint(x: clip.bounds.minX, y: y))
                    scroll.reflectScrolledClipView(clip)
                }
                return
            }
            guard let saved = self.restoring, let view = self.rows[saved.id]?.view, let clip = self.clip,
                  view.window != nil, view.bounds.height > 0 else { return }
            let actualY = view.convert(view.bounds, to: clip).minY - clip.bounds.minY
            let shift = actualY - saved.y
            guard abs(shift) > 0.5 else { return }
            clip.scroll(to: NSPoint(x: clip.bounds.minX, y: clip.bounds.minY + shift))
            clip.enclosingScrollView?.reflectScrolledClipView(clip)
        }
    }
}

@MainActor
private final class ChatAnchorView: NSView {
    var id = ""
    weak var store: ChatViewportAnchors?
    override func viewDidMoveToWindow() { super.viewDidMoveToWindow(); if window != nil { store?.register(self) } }
    override func layout() { super.layout(); store?.queueCorrection() }
}

@MainActor
private struct ChatRowAnchorReader: NSViewRepresentable {
    let id: String
    let store: ChatViewportAnchors
    func makeNSView(context: Context) -> ChatAnchorView {
        let view = ChatAnchorView(); view.id = id; view.store = store; view.postsFrameChangedNotifications = true; return view
    }
    func updateNSView(_ view: ChatAnchorView, context: Context) {
        if view.id != id { view.store?.unregister(view); view.id = id }
        view.store = store; store.register(view)
    }
    static func dismantleNSView(_ view: ChatAnchorView, coordinator: ()) { view.store?.unregister(view) }
}

@MainActor
struct NativeConversationView: View {
    @Bindable var state: WorkbenchState
    @Binding var showDocument: Bool
    var contentInset: CGFloat = 24
    var coveredByDocument = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.nativeMotionPaused) private var motionPaused
    @State private var metrics = ChatScrollMetrics(atBottom: true)
    @State private var previous: [JSONValue] = []
    @State private var entering: Set<String> = []
    @State private var initialized = false
    @State private var unseen = false
    @State private var loadingOlder = false
    @State private var anchors = ChatViewportAnchors()
    var body: some View {
        let rows = chatRows(job: state.job, events: state.events)
        ScrollViewReader { proxy in
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 13) {
                NativeChatBubble(actor: "user", model: ChatModel(), event: ["at":state.job["created"]], content: state.job["request"].string) { document(state.job["request"].string) }
                    .equatable().id("original-request")
                if state.detail["has_older"].bool {
                    NativeAsyncButton(title: "이전 기록 더 보기", symbol: "clock.arrow.circlepath") {
                        let jobID = state.selectedID
                        guard !loadingOlder else { return }
                        guard let before = state.events.map({ $0["id"].int }).min() else { return }
                        anchors.beginRequest(oldestID: before) { state.events.map({ $0["id"].int }).min() ?? before }
                        loadingOlder = true
                        await state.loadOlder()
                        guard state.selectedID == jobID else { return }
                        let saved = anchors.finishRequest()
                        if state.events.contains(where: { $0["id"].int < before && conversationKinds.contains($0["kind"].string) }), let saved {
                            anchors.restore(saved)
                            proxy.scrollTo(saved.id, anchor: .top)
                        }
                        loadingOlder = false
                    }
                }
                ForEach(rows) { row in
                    NativeChatBubble(actor: row.actor, model: row.model, event: row.event, content: chatContent(row.event), continuation: row.continuation, entering: entering.contains(row.id)) { document(chatContent(row.event)) }
                        .equatable().id(row.id)
                        .accessibilityIdentifier("conversation-" + row.id)
                        .background(ChatRowAnchorReader(id: row.id, store: anchors))
                }
                if rows.isEmpty { Text("작업자의 설명이 여기에 표시됩니다.").font(.callout).foregroundStyle(.secondary).padding(.vertical, 16) }
                if let actor = nativeChatActiveActor(job: state.job, events: state.events) {
                    HStack(spacing: 10) { NativeBrandAvatar(actor: actor, active: true); Text(chatActorName(actor) + " · 작업 중…").font(.callout).foregroundStyle(.secondary) }
                        .frame(maxWidth: .infinity, alignment: actor == "codex" ? .trailing : .leading)
                }
                Text(nativeStatus(state.job["status"].string) + " · " + nativePhase(state.job["phase"].string)).font(.caption).foregroundStyle(.secondary)
                    .accessibilityAddTraits(.updatesFrequently)
                DisclosureGroup("실행 설정 · 내부 기록 · 사용량") {
                    VStack(alignment: .leading, spacing: 12) {
                        NativeJSONRow(title: "모델·협업·승인·원본 편집", value: ["execution":state.job["execution"], "approval_mode":state.job["approval_mode"], "allow_edit":state.job["allow_edit"], "review":state.job["review"]])
                        if !state.job["instructions"].array.isEmpty { NativeJSONRow(title: "추가 지시 · 접수와 전달 기록", value: state.job["instructions"]) }
                        DisclosureGroup("내부 실행 기록 · 문제 진단용") {
                            ForEach(state.events.filter { !conversationKinds.contains($0["kind"].string) }, id: \.chatStableID) { event in NativeJSONRow(title: event["kind"].string + " · " + chatActorName(event["actor"].string), value: event) }
                        }
                        NativeUsageView(state: state).id(state.selectedID)
                        NativeQuotaView(state: state)
                    }.padding(.top, 10)
                }.font(.callout).padding(.top, 10)
                Color.clear.frame(height: 1).id("conversation-bottom")
            }.padding(.horizontal, contentInset).padding(.vertical, 20).frame(maxWidth: .infinity, alignment: .leading)
        }
        .onScrollGeometryChange(for: ChatScrollMetrics.self) { geometry in
            ChatScrollMetrics(atBottom: geometry.contentSize.height - geometry.contentOffset.y - geometry.containerSize.height <= 70, containerSize: geometry.containerSize)
        } action: { old, value in
            // Hidden conversation geometry must not overwrite the user's last visible scroll intent.
            guard !coveredByDocument else { return }
            let keepBottom = chatKeepBottomOnResize(previous: metrics, current: value, restoring: loadingOlder)
            if old.containerSize != value.containerSize { anchors.cancel() }
            metrics = value
            if keepBottom { proxy.scrollTo("conversation-bottom", anchor: .bottom); anchors.followEnd() }
            if value.atBottom { unseen = false }
        }
        .onChange(of: coveredByDocument) { _, covered in
            anchors.cancel()
            if !covered && metrics.atBottom {
                proxy.scrollTo("conversation-bottom", anchor: .bottom)
                anchors.followEnd()
            }
        }
        .overlay(alignment: .bottomTrailing) {
            if unseen { Button("새 메시지", systemImage: "arrow.down") { anchors.cancel(); proxy.scrollTo("conversation-bottom", anchor: .bottom); anchors.followEnd(); unseen = false }.buttonStyle(.borderedProminent).padding(16) }
        }
        .accessibilityIdentifier("conversationTimeline")
        .onAppear {
            guard !initialized else { return }; initialized = true; previous = state.events
            proxy.scrollTo("conversation-bottom", anchor: .bottom); anchors.followEnd()
        }
        .onChange(of: state.events) { _, value in
            guard initialized else { previous = value; return }
            let firstPage = previous.isEmpty
            let fresh = nativeChatNewIDs(previous: previous, current: value)
            let firstOld = previous.map { $0["id"].int }.min() ?? 0
            let backfill = (value.map { $0["id"].int }.min() ?? 0) < firstOld
            let autoScroll = metrics.atBottom && !loadingOlder && !backfill
            previous = value
            entering = backfill || reduceMotion || motionPaused ? [] : fresh
            if firstPage { proxy.scrollTo("conversation-bottom", anchor: .bottom); anchors.followEnd() }
            if !fresh.isEmpty {
                if autoScroll { anchors.cancel(); proxy.scrollTo("conversation-bottom", anchor: .bottom); anchors.followEnd() } else { unseen = true }
                Task { @MainActor in try? await Task.sleep(for: .milliseconds(300)); entering.subtract(fresh) }
            }
        }
        .onChange(of: state.selectedID) { _, _ in
            previous = state.events; entering = []; unseen = false; loadingOlder = false
            anchors.cancel()
            proxy.scrollTo("conversation-bottom", anchor: .bottom); anchors.followEnd()
        }
        }
    }
    private func document(_ text: String) { state.showDocument(["kind":"markdown", "text":.string(text), "job":.string(state.selectedID ?? "")]); showDocument = true }
}

private extension JSONValue { var chatStableID: String { nativeChatEventID(self) } }

#if CLAUDEX_CHECKS
@MainActor
func nativeChatSelfCheck() throws {
    let visible = chatReadingAnchor([("above", CGRect(x: 0, y: -120, width: 100, height: 100)), ("partial", CGRect(x: 0, y: -20, width: 100, height: 100)), ("next", CGRect(x: 0, y: 90, width: 100, height: 100)), ("below", CGRect(x: 0, y: 500, width: 100, height: 100))], viewportHeight: 400)
    precondition(visible?.id == "partial" && visible?.y == -20)
    precondition(chatReadingAnchor([("tall", CGRect(x: 0, y: -200, width: 100, height: 1000))], viewportHeight: 400)?.y == -200)
    let atEnd = ChatScrollMetrics(atBottom: true, containerSize: CGSize(width: 1250, height: 850))
    let smaller = ChatScrollMetrics(atBottom: false, containerSize: CGSize(width: 760, height: 540))
    precondition(chatKeepBottomOnResize(previous: atEnd, current: smaller, restoring: false))
    precondition(!chatKeepBottomOnResize(previous: atEnd, current: smaller, restoring: true))
    let reading = ChatScrollMetrics(atBottom: false, containerSize: atEnd.containerSize)
    precondition(!chatKeepBottomOnResize(previous: reading, current: smaller, restoring: false))
    precondition(!chatKeepBottomOnResize(previous: atEnd, current: atEnd, restoring: false))
    precondition(chatParticipantModelLabel("fable", actor: "claude") == "fable-5.1")
    precondition(chatParticipantModelLabel("opus", actor: "claude") == "opus-5.5")
    precondition(chatParticipantModelLabel("claude-opus-5-5", actor: "claude") == "opus-5.5")
    precondition(chatParticipantModelLabel("claude-sonnet-5-5", actor: "claude") == "sonnet-5.5")
    precondition(chatParticipantModelLabel("claude-fable-5-1", actor: "claude") == "fable-5.1")
    precondition(chatParticipantModelLabel("claude-opus-5-5[1m]", actor: "claude") == "opus-5.5[1m]")
    precondition(chatParticipantModelLabel("gpt-6.1-sol", actor: "codex") == "gpt-6.1-sol")
    precondition(chatParticipantModelLabel("custom-model", actor: "claude") == "custom-model")
    precondition(nativeChatMotionEnabled(active:true, visible:true, sceneActive:true, reduceMotion:false, paused:false))
    precondition(!nativeChatMotionEnabled(active:true, visible:true, sceneActive:true, reduceMotion:true, paused:false))
    precondition(!nativeChatMotionEnabled(active:true, visible:true, sceneActive:true, reduceMotion:false, paused:true))
    precondition(!nativeChatMotionEnabled(active:true, visible:false, sceneActive:true, reduceMotion:false, paused:false))
    precondition(!nativeChatMotionEnabled(active:false, visible:true, sceneActive:true, reduceMotion:false, paused:false))
    precondition(nativeChatNeedsDocument("| A | B |\n| --- | --- |\n| 1 | 2 |"))
    precondition(nativeChatNeedsDocument("질량은 $m = 2$ 입니다."))
    precondition(nativeChatNeedsDocument("\\(x + y\\)"))
    precondition(!nativeChatNeedsDocument("평범한 **본문**"))
    for text in ["", "한글 👩🏽‍💻 **강조**", #"가격 \$20"#, "$x$", "$$x$$", #"\[x\]"#, "A | B\n--- | ---", "| A | B |\n| :--- | ---: |", "a | b", "a\n---", String(repeating:"긴 일반 문장 ",count:1000)] {
        precondition(nativeChatNeedsDocument(text) == (text.range(of: chatDocumentPattern.pattern, options: .regularExpression) != nil), "Document detection must preserve existing matches")
    }

    precondition(chatDocumentPreview("$x = 2$\n\n본문") == nil)
    precondition(chatDocumentPreview("# 결과\n\n| A | B |\n| --- | --- |") == "# 결과")
    let old: JSONValue = ["id":10, "at":1, "kind":"message", "actor":"claude", "text":"first"]
    var updated = old; updated["text"] = "updated"
    let older: JSONValue = ["id":9, "at":0, "kind":"message", "actor":"claude"]
    let new: JSONValue = ["id":11, "at":2, "kind":"message", "actor":"codex"]
    precondition(nativeChatEventID(old) == nativeChatEventID(updated))
    precondition(nativeChatNewIDs(previous:[old], current:[older,updated]).isEmpty)
    precondition(nativeChatNewIDs(previous:[old], current:[updated,new]) == [nativeChatEventID(new)])
    precondition(nativeChatNewIDs(previous:[], current:[new]).isEmpty)
    let execution: JSONValue = ["id":8, "kind":"execution", "actor":"claude"]
    let child: JSONValue = ["id":12, "kind":"execution", "actor":"codex", "subagent_id":"child"]
    precondition(nativeChatActiveActor(job:["status":"running"], events:[execution,child]) == "claude")
    precondition(nativeChatActiveActor(job:["status":"waiting"], events:[execution]) == nil)
    precondition(nativeChatActiveActor(job:["status":"running"], events:[]) == nil)
    let blocks = chatMarkdownBlocks("# 제목\n\n**강조** [링크](https://example.com) `code`\n\n- 하나\n- 둘\n\n```swift\nlet x = 1\n```")
    precondition(blocks.contains { $0.heading == 1 })
    precondition(blocks.filter { $0.prefix == "•" }.count == 2)
    precondition(blocks.contains { $0.code && String($0.text.characters).contains("let x = 1") })
    precondition(blocks.flatMap { Array($0.text.runs) }.contains { $0.link != nil })
    precondition(blocks.flatMap { Array($0.text.runs) }.contains { $0.inlinePresentationIntent?.contains(.stronglyEmphasized) == true })
    let long = chatMarkdownPreview(chatMarkdownBlocks(String(repeating: "본문 ", count: 2000)))
    precondition(long.reduce(0) { $0 + $1.text.characters.count } <= 1401)
    let rows = chatRows(job:[:], events:[old,updated,new])
    precondition(rows[1].continuation && !rows[2].continuation)
    let modelJob: JSONValue = ["execution":["claude":["model":"configured", "effort":"high"], "host":["model":"host-default"]]]
    let modelEvents: [JSONValue] = [
        ["kind":"execution", "actor":"claude", "model":"first", "effort":"low"],
        ["kind":"session", "actor":"claude", "observed_models":["", "observed", ""]],
        ["kind":"message", "actor":"claude"],
        ["kind":"subagent", "actor":"claude", "subagent_id":"child", "state":"started", "model":"child-model"],
        ["kind":"message", "actor":"claude", "subagent_id":"child", "model":"child-observed"],
        ["kind":"execution", "actor":"claude", "model":"reset"],
        ["kind":"failure", "actor":"claude"],
        ["kind":"message", "actor":"", "model":"not-host"]
    ]
    let modelRows = chatRows(job: modelJob, events: modelEvents)
    precondition(modelRows[0].model.observed == "observed" && modelRows[0].model.effort == "low")
    precondition(modelRows[1].model.configured == "child-model" && modelRows[1].model.effort.isEmpty)
    precondition(modelRows[2].model.observed == "child-observed")
    precondition(modelRows[3].model.configured == "reset" && modelRows[3].model.observed.isEmpty && modelRows[3].model.effort == "low")
    precondition(modelRows[4].model.configured == "host-default" && modelRows[4].model.observed.isEmpty)
    let cached = chatMarkdownBlocks("**cached**")
    var edited = cached; edited[0].text = AttributedString("edited")
    precondition(chatMarkdownBlocks("**cached**")[0].text == cached[0].text)
    precondition(chatMarkdownBlocks("**updated**")[0].text != cached[0].text)
    precondition(ChatMarkdownCache.entries.countLimit == 128 && ChatMarkdownCache.entries.totalCostLimit == 8 * 1024 * 1024)
    print("Native chat stable IDs, live increments, actor selection, grouping and Markdown checks passed")
}
#endif
