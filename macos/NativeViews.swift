import SwiftUI
import AppKit
import UniformTypeIdentifiers

@MainActor
func nativeCanSubmit() -> Bool {
    !((NSApp.keyWindow?.firstResponder as? NSTextView)?.hasMarkedText() ?? false)
}

@MainActor
func nativeStatus(_ value: String) -> String {
    ["queued":"대기 중", "running":"진행 중", "waiting":"답변 기다림", "stopping":"중단 처리 중", "interrupted":"중단됨", "completed":"완료", "blocked":"확인 필요", "failed":"실행 실패"][value] ?? value
}

@MainActor
func nativePhase(_ value: String) -> String {
    ["queued":"차례를 기다립니다", "baseline":"기존 상태 확인", "plan":"계획 작성", "plan_review":"계획 검토", "work":"작업 진행", "final_review":"최종 검토", "done":"결과 전달"][value] ?? value
}

@MainActor
struct NativeAsyncButton: View {
    let title: String
    var symbol: String? = nil
    let action: @MainActor () async -> Void
    @State private var pending = false
    var body: some View {
        Button {
            guard !pending else { return }
            pending = true
            Task { await action(); pending = false }
        } label: {
            if pending { HStack { ProgressView().controlSize(.small); Text(title) } }
            else if let symbol { Label(title, systemImage: symbol) }
            else { Text(title) }
        }
        .disabled(pending)
    }
}

@MainActor
struct NativeJSONRow: View {
    let title: String
    let value: JSONValue
    var body: some View {
        DisclosureGroup(title) {
            Text(value.pretty).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

@MainActor
private struct NativeDocumentResizeHandle: NSViewRepresentable {
    let width: CGFloat
    let enabled: Bool
    let resize: (CGFloat) -> Void
    func makeNSView(context: Context) -> Handle { Handle() }
    func updateNSView(_ view: Handle, context: Context) {
        view.documentWidth = width
        view.resize = resize
        if view.enabled != enabled {
            view.enabled = enabled
            view.discardCursorRects()
            view.window?.invalidateCursorRects(for: view)
        }
    }
    final class Handle: NSView {
        var enabled = false
        var documentWidth: CGFloat = 0
        var resize: (CGFloat) -> Void = { _ in }
        private var initialX: CGFloat = 0
        private var initialWidth: CGFloat = 0
        private var cursorTracking: NSTrackingArea?
        private var hoverMonitor: Any?
        private var ownsHoverCursor = false
        override func viewWillMove(toWindow newWindow: NSWindow?) {
            if let hoverMonitor { NSEvent.removeMonitor(hoverMonitor); self.hoverMonitor = nil }
            if ownsHoverCursor { NSCursor.arrow.set(); ownsHoverCursor = false }
            super.viewWillMove(toWindow: newWindow)
        }
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard let window else { return }
            window.acceptsMouseMovedEvents = true
            hoverMonitor = NSEvent.addLocalMonitorForEvents(matching: [.mouseMoved]) { [weak self] event in
                guard let self else { return event }
                let inside = self.enabled && event.window === self.window && self.bounds.contains(self.convert(event.locationInWindow, from: nil))
                if inside {
                    self.ownsHoverCursor = true
                    // HostingView and WebKit also update cursors while routing this event.
                    // Apply the divider cursor after that routing, only while still over it.
                    DispatchQueue.main.async { [weak self] in
                        guard let self, self.enabled, let window = self.window,
                              self.bounds.contains(self.convert(window.mouseLocationOutsideOfEventStream, from: nil)) else { return }
                        NSCursor.resizeLeftRight.set()
                    }
                } else if self.ownsHoverCursor {
                    self.ownsHoverCursor = false
                    NSCursor.arrow.set()
                }
                return event
            }
        }
        override func updateTrackingAreas() {
            if let cursorTracking { removeTrackingArea(cursorTracking) }
            super.updateTrackingAreas()
            let area = NSTrackingArea(rect: .zero, options: [.activeAlways, .inVisibleRect, .cursorUpdate, .mouseEnteredAndExited], owner: self)
            addTrackingArea(area)
            cursorTracking = area
        }
        override func cursorUpdate(with event: NSEvent) {
            if enabled { NSCursor.resizeLeftRight.set() }
        }
        override func mouseEntered(with event: NSEvent) { cursorUpdate(with: event) }
        override func resetCursorRects() {
            super.resetCursorRects()
            if enabled { addCursorRect(bounds, cursor: .resizeLeftRight) }
        }
        override func setFrameSize(_ newSize: NSSize) {
            guard frame.size != newSize else { return }
            super.setFrameSize(newSize)
            window?.invalidateCursorRects(for: self)
            needsDisplay = true
        }
        override func hitTest(_ point: NSPoint) -> NSView? { enabled ? super.hitTest(point) : nil }
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override func draw(_ dirtyRect: NSRect) {
            NSColor.separatorColor.setFill()
            NSRect(x: bounds.midX - 0.5, y: 0, width: 1, height: bounds.height).fill()
        }
        override func mouseDown(with event: NSEvent) {
            initialX = event.locationInWindow.x
            initialWidth = documentWidth
        }
        override func mouseDragged(with event: NSEvent) {
            guard enabled else { return }
            NSCursor.resizeLeftRight.set()
            resize(initialWidth - (event.locationInWindow.x - initialX))
        }
        override func mouseUp(with event: NSEvent) {
            mouseDragged(with: event)
            window?.invalidateCursorRects(for: self)
        }
    }
}

@MainActor
struct NativeWorkspaceView: View {
    @Bindable var state: WorkbenchState
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var searchFocused: Bool
    @State private var filtersExpanded = false
    @State private var preferredDocumentWidth: CGFloat?
    private var documentVisible: Bool {
        state.documentPanelVisible && state.selectedID != nil && !state.documentRequest.isNull && state.documentRequest["job"].string == state.selectedID
    }
    private var title: String { state.job["title"].string.isEmpty ? "Claudex Workbench" : state.job["title"].string }
    private var filterCount: Int {
        [!state.projectFilter.isEmpty, !state.statusFilter.isEmpty && state.statusFilter != "all", state.archiveFilter != "active"].filter { $0 }.count
    }
    private var hasSearch: Bool { !state.searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    private func clearSearchAndFilters() {
        state.searchQuery = ""
        state.projectFilter = ""
        state.statusFilter = "all"
        state.archiveFilter = "active"
    }
    var body: some View {
        NavigationSplitView {
            VStack(spacing: 12) {
                HStack(spacing: 6) {
                    TextField("작업 검색", text: $state.searchQuery)
                        .textFieldStyle(.roundedBorder).focused($searchFocused).accessibilityIdentifier("jobSearch")
                        .onChange(of: state.searchQuery) { _, value in Task { await state.search(value) } }
                    if !state.searchQuery.isEmpty {
                        Button { state.searchQuery = ""; searchFocused = true } label: {
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                        }.buttonStyle(.plain).help("검색어 지우기").accessibilityLabel("검색어 지우기")
                            .accessibilityIdentifier("clearJobSearch")
                    }
                }
                DisclosureGroup(filterCount == 0 ? "필터" : "필터 · \(filterCount)개 적용", isExpanded: $filtersExpanded) {
                    VStack(spacing: 8) {
                        NativeCompactField("프로젝트") {
                            Picker("프로젝트", selection: $state.projectFilter) {
                                Text("모든 프로젝트").tag("")
                                ForEach(state.projectPaths, id: \.self) { path in Text(URL(fileURLWithPath: path).lastPathComponent).tag(path) }
                            }.pickerStyle(.menu).lineLimit(1).truncationMode(.middle)
                                .frame(minWidth: 0, maxWidth: .infinity)
                        }
                        NativeCompactField("상태") {
                            Picker("상태", selection: $state.statusFilter) {
                                Text("모든 상태").tag("all")
                                ForEach(["queued","running","waiting","stopping","completed","blocked","failed","interrupted"], id: \.self) { Text(nativeStatus($0)).tag($0) }
                            }.pickerStyle(.menu).fixedSize()
                        }.frame(maxWidth: .infinity, alignment: .leading)
                        NativeCompactField("보관함") {
                            Picker("보관함", selection: $state.archiveFilter) {
                                Text("작업").tag("active"); Text("보관").tag("archived"); Text("모두").tag("all")
                            }.pickerStyle(.menu).fixedSize()
                        }.frame(maxWidth: .infinity, alignment: .leading)
                    }.padding(.top, 8)
                }.accessibilityIdentifier("jobFilters")
                NativeActiveFiltersView(state: state)
                List(selection: Binding(get: { state.selectedID }, set: { id in if let id { Task { await select(id) } } })) {
                    ForEach(state.visibleJobs) { job in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(alignment: .top, spacing: 6) {
                                Text(job.title).font(.body.weight(.medium)).lineLimit(2)
                                if state.pinnedJobIDs.contains(job.id) {
                                    Image(systemName: "pin.fill").font(.caption).foregroundStyle(.secondary)
                                        .accessibilityLabel("고정된 작업")
                                }
                            }
                            Label(nativeStatus(job.status), systemImage: ["queued": "clock", "running": "arrow.triangle.2.circlepath", "waiting": "questionmark.bubble", "stopping": "stop.circle", "interrupted": "pause.circle", "completed": "checkmark.circle", "blocked": "exclamationmark.triangle", "failed": "xmark.circle"][job.status] ?? "questionmark.circle")
                                .font(.caption).foregroundStyle(.secondary)
                            if let match = state.searchMatches.first(where: { $0["id"].string == job.id }) {
                                Text(match["snippet"].string).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                            }
                        }.tag(job.id).padding(.vertical, 5).help(job.project)
                            .contextMenu {
                                Button(state.pinnedJobIDs.contains(job.id) ? "고정 해제" : "목록 상단에 고정", systemImage: state.pinnedJobIDs.contains(job.id) ? "pin.slash" : "pin") { state.togglePin(job.id) }
                            }
                            .accessibilityAction(named: Text(state.pinnedJobIDs.contains(job.id) ? "고정 해제" : "목록 상단에 고정")) { state.togglePin(job.id) }
                    }
                }.listStyle(.sidebar)
                    .scrollIndicators(.never)
                    .overlay {
                        if state.connected && !state.searching && state.visibleJobs.isEmpty {
                            VStack(spacing: 8) {
                                Label(hasSearch || filterCount > 0 ? "일치하는 작업 없음" : "아직 작업이 없습니다", systemImage: hasSearch || filterCount > 0 ? "magnifyingglass" : "tray")
                                    .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
                                if hasSearch || filterCount > 0 {
                                    Button("검색·필터 초기화", action: clearSearchAndFilters)
                                        .controlSize(.small).accessibilityIdentifier("clearJobFilters")
                                }
                            }.padding(12).accessibilityIdentifier("jobListEmpty")
                        }
                    }
                    .frame(minHeight: 40).accessibilityIdentifier("jobList")
                HStack {
                    Text("\(state.visibleJobs.count) / \(state.jobs.count)개 작업").font(.caption).foregroundStyle(.secondary)
                    Image(systemName: state.connected ? "checkmark.circle" : "network").foregroundStyle(.secondary).help(state.connected ? "로컬 연결됨" : "연결 확인 중").accessibilityLabel(state.connected ? "로컬 연결됨" : "연결 확인 중")
                    Spacer()
                    if state.searching { ProgressView().controlSize(.small) }
                }
                Divider()
                NativeSidebarQuotaView(state: state)
            }.padding(12).navigationTitle("작업")
                .navigationSplitViewColumnWidth(min: 200, ideal: 240, max: 320)
        } detail: {
            VStack(spacing: 0) {
                if let error = state.connectionError {
                    Label(error, systemImage: "network").font(.callout).padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading).background(.quaternary)
                        .accessibilityIdentifier("connectionError")
                }
                if let error = state.error {
                    HStack(alignment: .top) {
                        Label(error, systemImage: "exclamationmark.triangle").textSelection(.enabled)
                        Spacer()
                        Button("닫기", systemImage: "xmark") { state.error = nil }.labelStyle(.iconOnly)
                    }.font(.callout).padding(12).background(.quaternary)
                }
                GeometryReader { geometry in
                let detailWidth = geometry.size.width
                let wide = detailWidth >= 900
                let baseDocumentWidth = nativeDocumentWidth(preferredDocumentWidth, available: detailWidth)
                let documentWidth = documentVisible ? (wide ? baseDocumentWidth : detailWidth) : 0
                let dividerWidth: CGFloat = documentVisible && wide ? 8 : 0
                let panelWidth = wide ? baseDocumentWidth : detailWidth
                let conversationWidth = documentVisible && wide ? max(0, detailWidth - panelWidth - 8) : detailWidth
                // Reflow the conversation once; animate only panel translation, never scroll-view widths.
                ZStack(alignment: .topLeading) {
                    conversation(contentInset: conversationWidth < 700 ? 16 : 24, covered: documentVisible && !wide)
                        .frame(width: conversationWidth, alignment: .topLeading)
                        .frame(minHeight: 0, maxHeight: .infinity, alignment: .topLeading)
                        .clipped().opacity(documentVisible && !wide ? 0 : 1)
                        .accessibilityHidden(documentVisible && !wide)
                        .disabled(documentVisible && !wide)
                        .allowsHitTesting(!documentVisible || wide)
                        .animation(nil, value: documentVisible)
                        .onChange(of: documentVisible && !wide) { _, hidden in
                            if hidden { NSApp.keyWindow?.makeFirstResponder(nil) }
                        }
                    NativeDocumentResizeHandle(width: documentWidth, enabled: dividerWidth > 0) { width in
                        preferredDocumentWidth = nativeDocumentWidth(width, available: detailWidth)
                    }
                        .frame(width: 8).frame(maxHeight: .infinity)
                        .offset(x: documentVisible && wide ? detailWidth - panelWidth - 8 : detailWidth)
                        .animation(reduceMotion ? nil : .easeInOut(duration: 0.24), value: documentVisible)
                        .opacity(dividerWidth > 0 ? 1 : 0).allowsHitTesting(dividerWidth > 0)
                        .accessibilityElement().accessibilityLabel("문서 패널 너비")
                        .accessibilityValue("\(Int(documentWidth))포인트")
                        .accessibilityAdjustableAction { direction in
                            switch direction {
                            case .increment: preferredDocumentWidth = nativeDocumentWidth(documentWidth + 40, available: detailWidth)
                            case .decrement: preferredDocumentWidth = nativeDocumentWidth(documentWidth - 40, available: detailWidth)
                            @unknown default: break
                            }
                        }
                        .accessibilityHidden(dividerWidth == 0).accessibilityIdentifier("documentResizeHandle")
                    VStack(spacing: 0) {
                        HStack {
                            Label(state.documentRequest["name"].string.isEmpty ? "결과 문서" : state.documentRequest["name"].string, systemImage: "doc.richtext")
                                .font(.headline).lineLimit(1)
                            Spacer()
                            Button {
                                if !wide { state.selectedTab = "timeline" }
                                state.documentPanelVisible = false
                            } label: {
                                if wide { Image(systemName: "xmark").frame(width: 24, height: 24) }
                                else { Label("대화로 돌아가기", systemImage: "arrow.left") }
                            }
                                .buttonStyle(.borderless)
                                .accessibilityLabel(wide ? "문서 닫기" : "대화로 돌아가기")
                                .help(wide ? "문서 닫기" : "대화로 돌아가기")
                                .accessibilityIdentifier("closeDocument")
                        }.padding(.horizontal, 16).padding(.vertical, 10)
                        Divider()
                        NativeDocumentView(state: state).accessibilityIdentifier("documentSurface")
                    }
                    .frame(width: panelWidth)
                    .frame(minHeight: 0, maxHeight: .infinity, alignment: .topLeading)
                    .background(.background)
                    .offset(x: documentVisible ? detailWidth - panelWidth : detailWidth)
                    .animation(reduceMotion ? nil : .easeInOut(duration: 0.24), value: documentVisible)
                    .accessibilityHidden(!documentVisible).allowsHitTesting(documentVisible)
                }
                .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .topLeading)
                .clipped()
                }
            }.frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity).navigationTitle(title)
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button("새 작업", systemImage: "plus") { state.showComposer = true }.disabled(!state.connected).accessibilityIdentifier("newJob")
            }
            ToolbarItem {
                Button(documentVisible ? "문서 숨기기" : "문서 보기", systemImage: documentVisible ? "doc.text.fill" : "doc.text") { toggleDocument() }
                    .foregroundStyle(documentVisible ? Color.accentColor : Color.primary)
                    .help(documentVisible ? "문서 패널 숨기기" : "결과 문서 보기")
                    .disabled(state.selectedID == nil || state.job.isNull).accessibilityIdentifier("toggleDocument")
            }
            ToolbarItem {
                NativeAsyncButton(title: "새로고침", symbol: "arrow.clockwise") { await state.refresh() }.disabled(state.refreshing)
            }
            ToolbarItem { SettingsLink { Label("설정", systemImage: "gearshape") } }
        }
        .sheet(isPresented: $state.showComposer) { NativeComposerView(state: state) }
        .alert("사용 한도 경고", isPresented: Binding(get: { state.quotaWarning != nil }, set: { if !$0 { state.quotaWarning = nil } })) {
            Button("그래도 시작") { Task { await state.createJob(acknowledgeQuota: true) } }
            Button("취소", role: .cancel) { state.quotaWarning = nil }
        } message: { Text(state.quotaWarning ?? "") }
        .onChange(of: state.searchFocusRequest) { _, _ in searchFocused = true }
        .onChange(of: state.selectedID) { _, _ in state.documentPanelVisible = false }
        .onChange(of: state.documentRequest) { _, value in
            if !value.isNull && value["job"].string == state.selectedID { state.documentPanelVisible = true }
        }
        .onReceive(NotificationCenter.default.publisher(for: Notification.Name("ClaudexToggleDocument"))) { _ in toggleDocument() }
    }
    @ViewBuilder private func conversation(contentInset: CGFloat, covered: Bool) -> some View {
        if state.selectedID == nil {
            ContentUnavailableView {
                Label("무엇을 함께 할까요?", systemImage: "bubble.left.and.bubble.right")
            } description: { Text(state.connected ? "요청을 맡기고 두 작업자의 진행과 검토를 확인하세요." : "로컬 작업실에 연결하는 중입니다.") }
            actions: { Button("새 작업") { state.showComposer = true }.disabled(!state.connected) }
        } else if state.job.isNull {
            ProgressView("작업을 읽는 중…").frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            NativeJobDetailView(state: state, showDocument: $state.documentPanelVisible, contentInset: contentInset, coveredByDocument: covered)
                .id(state.selectedID)
        }
    }
    private func toggleDocument() {
        guard state.selectedID != nil, !state.job.isNull else { return }
        if documentVisible { state.documentPanelVisible = false }
        else {
            if state.documentRequest.isNull || state.documentRequest["job"].string != state.selectedID {
                state.showDocument(["kind":"markdown", "text": state.job["result"].string.isEmpty ? "완성된 결과가 여기에 표시됩니다." : state.job["result"], "job": .string(state.selectedID ?? "")])
            }
            state.documentPanelVisible = true
        }
    }
    private func select(_ id: String) async {
        await state.selectJob(id)
        guard state.selectedID == id, let match = state.searchMatches.first(where: { $0["id"].string == id }) else { return }
        switch match["field"].string {
        case "review": state.selectedTab = "review"
        case "request":
            state.selectedTab = "timeline"
            state.showDocument(["kind":"markdown", "text": state.job["request"], "job": .string(id), "search": .string(state.searchQuery)])
        case "result":
            state.selectedTab = "result"
            state.showDocument(["kind":"markdown", "text": state.job["result"], "job": .string(id), "search": .string(state.searchQuery)])
        default: break
        }
    }
}

struct NativeCompactField<Content: View>: View {
    let title: String
    let content: Content
    init(_ title: String, @ViewBuilder content: () -> Content) { self.title = title; self.content = content() }
    var body: some View {
        HStack(spacing: 6) {
            Text(title).font(.callout).fixedSize()
            content.labelsHidden()
        }.controlSize(.small)
    }
}

func nativeRequiredFilePaths(_ text: String) -> [String] {
    var seen = Set<String>()
    return Array(text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
        .filter { !$0.isEmpty && seen.insert($0).inserted }.prefix(100))
}

struct NativeFileLabel: View {
    let name: String
    private var symbol: String {
        guard let type = UTType(filenameExtension: URL(fileURLWithPath: name).pathExtension) else { return "doc" }
        if type.conforms(to: .image) { return "photo" }
        if type.conforms(to: .pdf) { return "doc.richtext" }
        if type.conforms(to: .spreadsheet) { return "tablecells" }
        if type.conforms(to: .presentation) { return "rectangle.on.rectangle" }
        if type.conforms(to: .archive) { return "doc.zipper" }
        if type.conforms(to: .sourceCode) { return "chevron.left.forwardslash.chevron.right" }
        if type.conforms(to: .text) { return "doc.text" }
        if type.conforms(to: .movie) { return "film" }
        if type.conforms(to: .audio) { return "waveform" }
        return "doc"
    }
    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: symbol).font(.system(size: 21)).foregroundStyle(.secondary).frame(width: 28).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(URL(fileURLWithPath: name).lastPathComponent).font(.callout).lineLimit(1).truncationMode(.middle)
                let ext = URL(fileURLWithPath: name).pathExtension
                Text(ext.isEmpty ? "파일" : ext.uppercased()).font(.caption2).foregroundStyle(.secondary)
            }
        }
    }
}

@MainActor
struct NativeActiveFiltersView: View {
    @Bindable var state: WorkbenchState
    var body: some View {
        if !state.projectFilter.isEmpty || (!state.statusFilter.isEmpty && state.statusFilter != "all") || state.archiveFilter != "active" {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 90), alignment: .leading)], alignment: .leading, spacing: 6) {
                if !state.projectFilter.isEmpty {
                    chip(URL(fileURLWithPath: state.projectFilter).lastPathComponent, help: "프로젝트: " + state.projectFilter) { state.projectFilter = "" }
                }
                if !state.statusFilter.isEmpty && state.statusFilter != "all" {
                    chip(nativeStatus(state.statusFilter), help: "상태: " + nativeStatus(state.statusFilter)) { state.statusFilter = "all" }
                }
                if state.archiveFilter != "active" {
                    chip(state.archiveFilter == "archived" ? "보관" : "보관 포함", help: "보관함 필터") { state.archiveFilter = "active" }
                }
            }.accessibilityIdentifier("activeJobFilters")
        }
    }
    private func chip(_ title: String, help: String, clear: @escaping () -> Void) -> some View {
        Button(action: clear) {
            HStack(spacing: 5) {
                Text(title).lineLimit(1).truncationMode(.middle)
                Image(systemName: "xmark").font(.system(size: 8, weight: .semibold)).accessibilityHidden(true)
            }.font(.caption).padding(.horizontal, 8).padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.08), in: Capsule())
                .overlay(Capsule().strokeBorder(Color.accentColor.opacity(0.25)))
        }.buttonStyle(.plain).help(help).accessibilityLabel(help + " 해제")
    }
}

@MainActor
struct NativeComposerView: View {
    @Bindable var state: WorkbenchState
    @State private var confirmClear = false
    @State private var profilePath = ""
    @State private var validation: String?
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack { Text("새 작업 맡기기").font(.title2); Spacer(); Button("닫기") { state.showComposer = false }.keyboardShortcut(.cancelAction) }.padding()
            Form {
                Section("요청과 자료") {
                    VStack(alignment: .leading, spacing: 10) {
                        TextEditor(text: $state.draft.request).frame(height: 105).accessibilityLabel("요청").accessibilityIdentifier("composerRequest")
                        Text("\(state.draft.request.count) / 16,000자").font(.caption).foregroundStyle(.secondary)
                        NativeCompactField("폴더") {
                            TextField("프로젝트 폴더의 절대 경로", text: $state.draft.project).textFieldStyle(.roundedBorder).accessibilityIdentifier("composerProject")
                            Button("폴더 선택", systemImage: "folder") { state.pickProject() }.fixedSize()
                        }.onDrop(of: [UTType.fileURL], isTargeted: nil) { receiveFiles($0, directories: true) }
                        if !state.profiles.object.isEmpty {
                            NativeCompactField("저장한 폴더") {
                                Picker("저장한 폴더", selection: $profilePath) {
                                    Text("선택하세요").tag("")
                                    ForEach(state.profiles.object.keys.sorted(), id: \.self) { Text($0).tag($0) }
                                }.pickerStyle(.menu).fixedSize()
                                Button("불러오기") { state.loadProjectProfile(profilePath) }.disabled(profilePath.isEmpty)
                            }
                        }
                        HStack(spacing: 8) {
                            Button("이 폴더 설정 저장") { state.saveProjectProfile() }.disabled(state.draft.project.isEmpty)
                            Button("설정 불러오기") { state.loadProjectProfile(state.draft.project) }.disabled(state.profiles[state.draft.project].isNull)
                            Button("저장 설정 삭제") { state.deleteProjectProfile(state.draft.project) }.disabled(state.profiles[state.draft.project].isNull)
                        }
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 16) { kindControl; leadControl; reviewControl }.fixedSize(horizontal: true, vertical: false)
                            VStack(alignment: .leading, spacing: 8) {
                                HStack(spacing: 16) { kindControl; leadControl }
                                reviewControl
                            }
                        }.accessibilityIdentifier("composeScopeControls")
                        Text("개발은 Codex, 연구·문서는 Claude가 자동 담당합니다. 작업 영향에 따라 서버가 검토 범위를 늘릴 수 있습니다.").font(.caption).foregroundStyle(.secondary)
                        HStack(spacing: 8) {
                            Text("검토 필수 파일").font(.caption.weight(.medium)).foregroundStyle(.secondary)
                            Button("파일 선택", systemImage: "doc.badge.plus") { state.pickRequiredFiles() }
                        }
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 200), alignment: .leading)], alignment: .leading, spacing: 8) {
                            ForEach(nativeRequiredFilePaths(state.draft.requiredFiles), id: \.self) { path in
                                HStack(spacing: 8) {
                                    Button { state.onPreviewFile?(path) } label: { NativeFileLabel(name: URL(fileURLWithPath: path).lastPathComponent) }
                                        .buttonStyle(.plain).frame(maxWidth: .infinity, alignment: .leading)
                                        .disabled(!path.hasPrefix("/")).help(path).accessibilityLabel(URL(fileURLWithPath: path).lastPathComponent + " 미리보기")
                                    Button { state.removeRequiredFile(path) } label: { Image(systemName: "xmark") }
                                        .buttonStyle(.borderless).help("첨부 목록에서 제거").accessibilityLabel(URL(fileURLWithPath: path).lastPathComponent + " 첨부 제거")
                                }.padding(8).background(.quaternary.opacity(0.4), in: RoundedRectangle(cornerRadius: 8))
                            }
                        }
                        DisclosureGroup("파일 경로 직접 입력") {
                            TextEditor(text: $state.draft.requiredFiles).frame(minHeight: 65).accessibilityLabel("필수 파일 절대 경로, 한 줄에 하나")
                                .onDrop(of: [UTType.fileURL], isTargeted: nil) { receiveFiles($0, directories: false) }
                            Text("절대 경로를 한 줄에 하나씩 입력하세요. 최대 100개입니다.").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                Section("모델과 협업") {
                    VStack(alignment: .leading, spacing: 10) {
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 16) { collaborationControls }.fixedSize(horizontal: true, vertical: false)
                            VStack(alignment: .leading, spacing: 8) { collaborationControls }
                        }
                        modelRow("Claude", model: $state.draft.claudeModel, effort: $state.draft.claudeEffort, candidates: ["claude-sonnet-5-5", "claude-opus-5-5", "fable"])
                        modelRow("Codex", model: $state.draft.codexModel, effort: $state.draft.codexEffort, candidates: ["gpt-6.1-sol", "gpt-6-astra", "gpt-6-luna"])
                        Text("작업 방식에 따라 기본 모델을 채웁니다. Sol 6.1: gpt-6.1-sol. 자동 분담은 하위 작업 단계당 6회·동시 2개, 그 외 단계당 2회입니다. 연구·검토 하위 작업은 읽기 전용입니다.").font(.caption).foregroundStyle(.secondary)
                    }
                }
                Section("권한과 실행 한도") {
                    VStack(alignment: .leading, spacing: 10) {
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 16) { permissionControls }.fixedSize(horizontal: true, vertical: false)
                            VStack(alignment: .leading, spacing: 8) { permissionControls }
                        }
                        Text("개발은 원본 폴더에서 수정합니다. 연구·문서는 원본 보존이 기본입니다.").font(.caption).foregroundStyle(.secondary)
                        HStack(spacing: 20) {
                            NativeCompactField("실행 시간: \(state.draft.minutes)분") { Stepper("실행 시간", value: $state.draft.minutes, in: 0...1440).fixedSize() }
                            NativeCompactField("단계 시작: \(state.draft.calls)회") { Stepper("단계 시작", value: $state.draft.calls, in: 0...100).fixedSize() }
                        }
                        Text("0은 무제한입니다. 질문 대기 시간과 내부 API 호출 횟수는 포함하지 않습니다.").font(.caption).foregroundStyle(.secondary)
                        Text("담당자 검증은 최소 1회, 최종 검토는 2회, 계획·최종 검토는 4회입니다. 보완·재검토는 추가 횟수를 사용합니다. 자동은 요청에 따라 결정됩니다.").font(.caption).foregroundStyle(.secondary)
                        NativeQuotaView(state: state)
                    }
                }
            }.formStyle(.grouped).controlSize(.small).disabled(state.busy)
                .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            if let validation { Text(validation).foregroundStyle(.red).padding(.horizontal).accessibilityAddTraits(.updatesFrequently) }
            if let error = state.error { Text(error).foregroundStyle(.red).padding(.horizontal).textSelection(.enabled) }
            HStack {
                Button("초안 삭제", role: .destructive) { confirmClear = true }
                Text("초안은 이 Mac에 저장됩니다.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                NativeAsyncButton(title: "작업 시작", symbol: "paperplane") {
                    guard nativeCanSubmit() else { return }
                    validation = validate()
                    if validation == nil { await state.createJob() }
                }.disabled(state.busy).accessibilityIdentifier("composerSubmit")
            }.padding()
        }.frame(minWidth: 560, idealWidth: 700, maxWidth: .infinity, minHeight: 480, idealHeight: 560, maxHeight: .infinity)
        .onChange(of: state.draft) { _, _ in state.saveDraft() }
        .onReceive(NotificationCenter.default.publisher(for: Notification.Name("ClaudexSubmitRequest"))) { _ in
            guard state.showComposer && !state.busy && nativeCanSubmit() else { return }
            validation = validate()
            if validation == nil { Task { await state.createJob() } }
        }
        .confirmationDialog("작성 중인 요청과 저장된 답변 초안을 삭제할까요? 등록된 작업은 유지됩니다.", isPresented: $confirmClear) {
            Button("초안 삭제", role: .destructive) { state.clearDrafts() }
        }
    }
    private var kindControl: some View {
        NativeCompactField("작업 종류") {
            Picker("작업 종류", selection: $state.draft.kind) { Text("자동 판단").tag("auto"); Text("개발").tag("code"); Text("조사·연구").tag("research"); Text("문서").tag("document") }.pickerStyle(.menu).fixedSize().accessibilityIdentifier("composeKind")
        }
    }
    private var leadControl: some View {
        NativeCompactField("주 담당자") {
            Picker("주 담당자", selection: $state.draft.lead) { Text("자동 배정").tag("auto"); Text("Claude").tag("claude"); Text("Codex").tag("codex") }.pickerStyle(.menu).fixedSize().accessibilityIdentifier("composeLead")
        }
    }
    private var reviewControl: some View {
        NativeCompactField("검토 범위") {
            Picker("검토 범위", selection: $state.draft.review) { Text("자동").tag("auto"); Text("최종 검토").tag("final"); Text("계획·최종").tag("full"); Text("담당자 검증").tag("none") }.pickerStyle(.menu).fixedSize().accessibilityIdentifier("composeReview")
        }
    }
    @ViewBuilder private var collaborationControls: some View {
        NativeCompactField("작업 방식") {
            Picker("작업 방식", selection: Binding(get: { state.draft.tier }, set: applyTier)) {
                Text("자동 분담").tag("orchestrated"); Text("기본").tag("basic"); Text("고정 협업").tag("standard"); Text("심층").tag("deep")
            }.pickerStyle(.menu).fixedSize()
        }
        Toggle("서브에이전트 호출 허용", isOn: $state.draft.subagents).toggleStyle(.checkbox).fixedSize()
    }
    @ViewBuilder private var permissionControls: some View {
        NativeCompactField("승인 방식") {
            Picker("승인 방식", selection: $state.draft.approvalMode) { Text("범위 내 자동 진행").tag("scoped"); Text("매번 확인").tag("manual") }.pickerStyle(.menu).fixedSize()
        }
        Toggle("연구·문서 원본 편집 허용", isOn: $state.draft.allowEdit).toggleStyle(.checkbox).fixedSize()
    }
    private func modelRow(_ provider: String, model: Binding<String>, effort: Binding<String>, candidates: [String]) -> some View {
        HStack(spacing: 12) {
            NativeCompactField(provider) {
                TextField(provider + " 모델", text: model).textFieldStyle(.roundedBorder).frame(minWidth: 130, maxWidth: .infinity)
                    .accessibilityLabel(provider + " 모델")
                Menu("후보") { ForEach(candidates, id: \.self) { value in Button(value) { model.wrappedValue = value } } }.fixedSize()
            }
            NativeCompactField("노력") { effortPicker(provider + " 노력", selection: effort).pickerStyle(.menu).fixedSize() }
        }
    }
    private func applyTier(_ tier: String) {
        state.draft.tier = tier
        let settings: (String,String,String,String,Bool)
        switch tier {
        case "basic": settings = ("claude-sonnet-5-5", "medium", "gpt-6.1-sol", "low", false)
        case "standard": settings = ("claude-opus-5-5", "medium", "gpt-6.1-sol", "medium", true)
        default: settings = ("fable", "high", "gpt-6-astra", "high", true)
        }
        state.draft.claudeModel = settings.0; state.draft.claudeEffort = settings.1
        state.draft.codexModel = settings.2; state.draft.codexEffort = settings.3; state.draft.subagents = settings.4
    }
    private func effortPicker(_ title: String, selection: Binding<String>) -> some View {
        Picker(title, selection: selection) { Text("CLI 기본").tag(""); Text("low").tag("low"); Text("medium").tag("medium"); Text("high").tag("high") }
    }
    private func validate() -> String? {
        let draft = state.draft
        if draft.request.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || draft.request.count > 16000 { return "요청을 1~16,000자로 입력하세요." }
        var directory: ObjCBool = false
        if !draft.project.hasPrefix("/") || !FileManager.default.fileExists(atPath: draft.project, isDirectory: &directory) || !directory.boolValue { return "존재하는 프로젝트 폴더의 절대 경로를 입력하세요." }
        let paths = draft.requiredFiles.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        if paths.count > 100 || paths.contains(where: { !$0.hasPrefix("/") || $0.contains("\0") || $0.count > 4096 }) { return "필수 파일은 절대 경로로 최대 100개까지 입력하세요." }
        return nil
    }
    private func receiveFiles(_ providers: [NSItemProvider], directories: Bool) -> Bool {
        guard !providers.isEmpty else { return false }
        for provider in providers.prefix(directories ? 1 : 100) {
            provider.loadObject(ofClass: NSURL.self) { value, _ in
                guard let url = value as? URL, url.isFileURL, let info = try? url.resourceValues(forKeys: [.isDirectoryKey, .isRegularFileKey]), directories ? info.isDirectory == true : info.isRegularFile == true else { return }
                let path = url.path
                Task { @MainActor in
                    if directories { state.draft.project = path; state.saveDraft() }
                    else { state.appendRequiredFiles([path]) }
                }
            }
        }
        return true
    }
}

@MainActor
struct NativeJobDetailView: View {
    @Bindable var state: WorkbenchState
    @State private var resumeTier = "orchestrated"
    @State private var resumeApproval = "scoped"
    @State private var confirmClone = false
    @State private var questionsOpen = false
    @State private var statusDetailsOpen = false
    @State private var guidanceExpanded = false
    @Binding var showDocument: Bool
    var contentInset: CGFloat = 24
    var coveredByDocument = false
    private var guidanceText: String { state.detail["guidance"]["text"].string }
    // ponytail: length heuristic; measure rendered lines if exact overflow detection becomes necessary.
    private var longGuidance: Bool { guidanceText.count > 150 || guidanceText.split(separator: "\n", omittingEmptySubsequences: false).count > 3 }
    private var guidanceContent: some View {
        Text(guidanceText).font(.callout).textSelection(.enabled)
            .lineLimit(longGuidance && !guidanceExpanded ? 3 : nil).fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
    private var terminal: Bool { ["completed","blocked","failed","interrupted"].contains(state.job["status"].string) }
    private var canResume: Bool {
        let job = state.job
        let capped = job["final_review_count"].int >= (job["final_review_limit"].isNull ? 2 : job["final_review_limit"].int)
        let recoverable = job["extension_pending"].bool || job["pending_final_review"]["verdict"]["verdict"].string == "APPROVED"
        return ["blocked","failed","interrupted"].contains(job["status"].string) && (!capped || recoverable) && !job["review_stalled"].bool
    }
    var body: some View {
        VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 6) {
                NativeConversationParticipantsView(job: state.job, events: state.events)
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top) {
                        statusDetails
                        Spacer(minLength: 8)
                        HStack(spacing: 8) { resumeActions; statusActions }.fixedSize(horizontal: true, vertical: false)
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        statusDetails
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 8) { resumeActions; statusActions }.fixedSize(horizontal: true, vertical: false)
                            VStack(alignment: .leading, spacing: 8) { resumeActions; statusActions }
                        }
                    }
                }
                if !guidanceText.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        if guidanceExpanded {
                            ScrollView { guidanceContent }.frame(maxHeight: 160)
                        } else {
                            guidanceContent
                        }
                        HStack(spacing: 8) {
                            if longGuidance {
                                Button(guidanceExpanded ? "접기" : "더 보기") { guidanceExpanded.toggle() }
                                    .accessibilityLabel(guidanceExpanded ? "안내 접기" : "안내 전체 보기")
                                    .accessibilityIdentifier("toggleGuidance")
                            }
                            let guidance = state.detail["guidance"]
                            if guidance["action"].string == "blocking" { NativeAsyncButton(title: "기다리는 작업") { await state.selectJob(guidance["job"].string) } }
                            else if guidance["action"].string == "review" { Button("검토 보기") { state.selectedTab = "review" } }
                            else if guidance["action"].string == "clone" { Button("새 작업 준비") { if state.draft.request.isEmpty { state.cloneSelected() } else { confirmClone = true } } }
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12).background(.quaternary, in: RoundedRectangle(cornerRadius: 8))
                }
                Picker("작업 내용", selection: $state.selectedTab) { Text("대화").tag("timeline"); Text("결과").tag("result"); Text("검토").tag("review"); Text("변경·근거").tag("changes") }
                    .pickerStyle(.segmented).labelsHidden().frame(maxWidth: 440, alignment: .leading).accessibilityIdentifier("jobTabs")
            }.frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, contentInset).padding(.vertical, 8)
            Divider()
            if state.selectedTab == "timeline" {
                NativeConversationView(state: state, showDocument: $showDocument, contentInset: contentInset, coveredByDocument: coveredByDocument)
                    .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if state.selectedTab == "result" { artifactControls }
                        NativeWorkflowView(state: state).id(state.selectedID)
                    }.frame(maxWidth: .infinity, alignment: .leading).padding(contentInset)
                }.accessibilityIdentifier("workflowDetails")
            }
        }
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .topLeading)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if state.selectedTab == "timeline" {
                NativeConversationComposer(state: state).padding(.horizontal, contentInset).padding(.vertical, 10)
                    .background(.bar)
            }
        }
        .sheet(isPresented: $questionsOpen) { NativePendingQuestionsView(state: state) }
        .onChange(of: state.selectedQuestions.isEmpty) { _, empty in if empty { questionsOpen = false } }
        .onChange(of: state.selectedID) { _, _ in guidanceExpanded = false }
        .onAppear { if state.selectedTab == "result" { resultDocument() } }
        .onChange(of: state.selectedTab) { _, tab in if tab == "result" { resultDocument() } }
        .onChange(of: state.job["result"]) { _, _ in if state.selectedTab == "result", state.documentRequest["kind"].string == "markdown" { resultDocument() } }
        .confirmationDialog("작성 중인 요청을 기존 작업의 요청으로 바꿀까요?", isPresented: $confirmClone) { Button("요청 바꾸기") { state.cloneSelected() } }
    }
    private var statusDetails: some View {
        DisclosureGroup(nativeStatus(state.job["status"].string) + " · " + nativePhase(state.job["phase"].string), isExpanded: $statusDetailsOpen) {
            VStack(alignment: .leading, spacing: 5) {
                Text(state.job["project"].string).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    .help(state.job["project"].string).textSelection(.enabled)
                if canResume || state.detail["extend_available"].bool {
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .top, spacing: 24) {
                            NativeStageProgressView(job: state.job)
                            executionSettings.fixedSize(horizontal: true, vertical: false)
                        }
                        VStack(alignment: .leading, spacing: 5) {
                            NativeStageProgressView(job: state.job)
                            executionSettings
                        }
                    }
                } else {
                    NativeStageProgressView(job: state.job)
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(.top, 4)
        }.font(.callout).accessibilityIdentifier("jobStatusDetails")
    }
    private var executionSettings: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { resumeSettings }
            VStack(alignment: .leading, spacing: 4) { resumeSettings }
        }.controlSize(.small).accessibilityIdentifier("resumeExecutionSettings")
    }
    @ViewBuilder private var resumeSettings: some View {
        NativeCompactField("작업 방식") { Picker("작업 방식", selection: $resumeTier) { Text("자동 분담").tag("orchestrated"); Text("기본").tag("basic"); Text("고정 협업").tag("standard"); Text("심층").tag("deep") }.pickerStyle(.menu).fixedSize() }
        NativeCompactField("승인") { Picker("승인", selection: $resumeApproval) { Text("범위 내 자동").tag("scoped"); Text("매번 확인").tag("manual") }.pickerStyle(.menu).fixedSize() }
    }
    @ViewBuilder private var statusActions: some View {
        if !state.selectedQuestions.isEmpty {
            Button("답변 필요 \(state.selectedQuestions.count)개", systemImage: "questionmark.bubble") { questionsOpen = true }
                .accessibilityIdentifier("pendingQuestions")
        }
        Menu("작업", systemImage: "ellipsis") {
            Button("복제하여 새 작업", systemImage: "plus.square.on.square") {
                if state.draft.request.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || state.draft.request == state.job["request"].string { state.cloneSelected() }
                else { confirmClone = true }
            }
            Button(state.job["archived"].bool ? "보관 해제" : "작업 보관", systemImage: state.job["archived"].bool ? "arrow.uturn.backward" : "archivebox") { Task { await state.jobAction("archive", body: ["archived": .bool(!state.job["archived"].bool)]) } }.disabled(!terminal && !state.job["archived"].bool)
            Divider()
            Button("Markdown 내보내기", systemImage: "square.and.arrow.up") { download("md") }
            Button("결과 묶음 ZIP", systemImage: "doc.zipper") { download("zip") }
            Button("PDF 저장", systemImage: "doc.text") { state.onPrint?("pdf") }
            Button("인쇄", systemImage: "printer") { state.onPrint?("print") }
        }.menuStyle(.borderlessButton).fixedSize().accessibilityIdentifier("jobActions")
        if !terminal { NativeAsyncButton(title: "중단", symbol: "stop.circle") { await state.jobAction("stop") }.disabled(state.job["status"].string == "stopping" || state.busy).accessibilityIdentifier("stopJob") }
    }
    @ViewBuilder private var resumeActions: some View {
        if canResume { NativeAsyncButton(title: "이어서 실행") { await state.jobAction("resume", body: ["approval_mode": .string(resumeApproval), "execution": ["tier": .string(resumeTier)]]) }.disabled(state.busy).accessibilityIdentifier("resumeJob") }
        if state.detail["extend_available"].bool { NativeAsyncButton(title: "보완·재검토") { await state.jobAction("extend-review", body: ["approval_mode": .string(resumeApproval), "execution": ["tier": .string(resumeTier)]]) }.disabled(state.busy).accessibilityIdentifier("extendReview") }
    }
    private var artifactControls: some View {
        VStack(alignment: .leading, spacing: 8) {
        HStack {
            Menu("결과 파일 \(state.artifacts.count)개", systemImage: "doc") {
                ForEach(state.artifacts, id: \.self) { name in
                    Button(name) { state.showDocument(["kind":"artifact", "job": .string(state.selectedID ?? ""), "endpoint": .string(artifactEndpoint(name)), "name": .string(name)]) }
                    Button(name + " 다운로드") { state.onDownload?(artifactEndpoint(name), name) }
                    Button(name + " Quick Look") { state.onPreview?(artifactEndpoint(name), name) }
                }
            }.disabled(state.artifacts.isEmpty)
            if state.documentRequest["kind"].string == "artifact" {
                let request = state.documentRequest
                let name = request["name"].string
                Text(name).font(.caption).lineLimit(1).textSelection(.enabled)
                if ["md", "markdown", "html", "htm"].contains(URL(fileURLWithPath: name).pathExtension.lowercased()) {
                    Toggle("원문", isOn: Binding(get: { state.documentRequest["raw"].bool }, set: { value in
                        var document = state.documentRequest.object; document["raw"] = .bool(value); state.showDocument(.object(document))
                    })).toggleStyle(.switch).controlSize(.small).accessibilityIdentifier("artifactRawToggle")
                }
            }
            if state.documentRequest["kind"].string != "markdown" { Button("작업 결과로 돌아가기") { resultDocument() } }
            Spacer()
        }
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 220), alignment: .leading)], alignment: .leading, spacing: 8) {
            ForEach(state.artifacts, id: \.self) { name in
                HStack(spacing: 8) {
                    Button {
                        state.showDocument(["kind":"artifact", "job": .string(state.selectedID ?? ""), "endpoint": .string(artifactEndpoint(name)), "name": .string(name)])
                    } label: { NativeFileLabel(name: name) }
                        .buttonStyle(.plain).frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityLabel(name + " 열기").help(name)
                    Menu {
                        Button("Quick Look", systemImage: "eye") { state.onPreview?(artifactEndpoint(name), name) }
                        Button("다운로드", systemImage: "arrow.down.to.line") { state.onDownload?(artifactEndpoint(name), name) }
                    } label: { Image(systemName: "ellipsis") }
                        .menuStyle(.borderlessButton).fixedSize().accessibilityLabel(name + " 파일 명령")
                }.padding(10).background(.quaternary.opacity(0.4), in: RoundedRectangle(cornerRadius: 10))
            }
        }.accessibilityIdentifier("artifactFileList")
        }
    }
    private func artifactEndpoint(_ name: String) -> String {
        "/api/artifacts/" + (state.selectedID ?? "") + "/" + (name.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed.subtracting(CharacterSet(charactersIn: "/?#"))) ?? "")
    }
    private func resultDocument() { state.showDocument(["kind":"markdown", "text": state.job["result"].string.isEmpty ? "완성된 결과가 여기에 표시됩니다." : state.job["result"], "job": .string(state.selectedID ?? "")]) }
    private func download(_ format: String) { guard let id = state.selectedID else { return }; state.onDownload?("/api/jobs/\(id)/export?format=\(format)", "claudex-\(id.prefix(8)).\(format)") }
}


@MainActor
private struct NativePendingQuestionsView: View {
    @Bindable var state: WorkbenchState
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        VStack(spacing: 0) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("답변이 필요한 요청").font(.title2)
                    Text("남은 요청 \(state.selectedQuestions.count)개").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button("닫기") { dismiss() }.keyboardShortcut(.cancelAction).accessibilityIdentifier("closeQuestions")
            }.padding(24)
            Divider()
            ScrollView {
                VStack(spacing: 16) {
                    ForEach(state.selectedQuestions, id: \.self) { NativeQuestionView(state: state, question: $0) }
                }.padding(24)
            }.accessibilityIdentifier("questionForms")
        }.frame(minWidth: 560, idealWidth: 640, minHeight: 400, idealHeight: 580)
    }
}

@MainActor
struct NativeQuestionView: View {
    @Bindable var state: WorkbenchState
    let question: JSONValue
    @State private var text = ""
    @State private var values: JSONValue = [:]
    @State private var initialized = false
    @State private var jsonInputs: [String:String] = [:]
    private var type: String { question["question_type"].string }
    var body: some View {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Label(type == "approval" || type == "form" ? "확인 요청" : "답변 요청", systemImage: type == "approval" || type == "form" ? "checkmark.shield" : "questionmark.bubble")
                        .font(.caption.weight(.medium)).foregroundStyle(.secondary)
                    Spacer()
                    if type == "questions" {
                        let items = question["questions"].array
                        let answered = items.filter { item in
                            let key = item["id"].string.isEmpty ? item["question"].string : item["id"].string
                            return !values[key].string.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        }.count
                        Text("\(answered) / \(items.count) 입력됨").font(.caption).monospacedDigit().foregroundStyle(.secondary)
                    }
                }
                Text(question["message"].string).font(.headline).textSelection(.enabled)
                if !question["explanation"].string.isEmpty { Text(question["explanation"].string).font(.callout).foregroundStyle(.secondary).textSelection(.enabled) }
                if !question["details"].isNull { NativeJSONRow(title: "요청 내용", value: question["details"]) }
                if type == "input" {
                    if question["isSecret"].bool { SecureField("비공개 답변", text: $text) }
                    else { options(question["options"].array, binding: $text); TextField("답변이나 자료 위치", text: $text, axis: .vertical).lineLimit(2...5) }
                } else if type == "questions" {
                    ForEach(question["questions"].array, id: \.self) { item in
                        let key = item["id"].string.isEmpty ? item["question"].string : item["id"].string
                        VStack(alignment: .leading) {
                            Text(item["question"].string)
                            if item["isSecret"].bool { SecureField("비공개 답변", text: stringBinding(key)) }
                            else { options(item["options"].array, binding: stringBinding(key)); TextField("직접 입력", text: stringBinding(key)) }
                        }
                    }
                } else if type == "form" {
                    ForEach(question["schema"]["properties"].object.keys.sorted(), id: \.self) { key in schemaField(key, schema: question["schema"]["properties"][key]) }
                }
                Divider().padding(.top, 2)
                HStack {
                    Spacer(minLength: 0)
                    NativeAsyncButton(title: type == "approval" || type == "form" ? "이번 요청 허용" : "답변 전달") {
                        guard nativeCanSubmit() else { return }
                        await state.answer(question, text: text, values: values, approved: true)
                    }.buttonStyle(.borderedProminent).controlSize(.small)
                        .disabled(state.busy || invalidRequired).accessibilityIdentifier("answerSubmit-" + question["id"].string)
                    if type == "approval" || type == "form" { NativeAsyncButton(title: "허용하지 않기") { await state.answer(question, text: text, values: values, approved: false) }.disabled(state.busy) }
                }
            }.frame(maxWidth: .infinity, alignment: .leading).disabled(state.busy)
        .padding(16).background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Color(nsColor: .separatorColor).opacity(0.6)))
        .accessibilityIdentifier("question-" + question["id"].string)
        .onAppear {
            guard !initialized else { return }; initialized = true
            let prior = state.answerDrafts[question["id"].string]
            text = prior["text"].string; values = prior["values"].isNull ? [:] : prior["values"]
        }
        .onChange(of: text) { _, _ in state.saveAnswerDraft(question, text: text, values: values) }
        .onChange(of: values) { _, _ in state.saveAnswerDraft(question, text: text, values: values) }
    }
    private var invalidRequired: Bool {
        if type == "input" { return text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        if type == "questions" { return question["questions"].array.contains { item in let key = item["id"].string.isEmpty ? item["question"].string : item["id"].string; return values[key].string.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } }
        if type == "form" {
            for (key, schema) in question["schema"]["properties"].object {
                let kind = schema["type"].string
                if ["number","integer"].contains(kind), !values[key].isNull {
                    guard case .number(let number) = values[key], number.isFinite, kind != "integer" || number.rounded() == number else { return true }
                }
                if ["object","array"].contains(kind), let raw = jsonInputs[key], !raw.isEmpty {
                    guard let data = raw.data(using: .utf8), let decoded = try? JSONDecoder().decode(JSONValue.self, from: data) else { return true }
                    if kind == "object" { guard case .object = decoded else { return true } }
                    if kind == "array" { guard case .array = decoded else { return true } }
                }
            }
        }
        return false
    }
    private func stringBinding(_ key: String) -> Binding<String> {
        Binding(get: { values[key].string }, set: { new in var map = values.object; map[key] = .string(new); values = .object(map) })
    }
    @ViewBuilder
    private func schemaField(_ key: String, schema: JSONValue) -> some View {
        let title = schema["title"].string.isEmpty ? (schema["description"].string.isEmpty ? key : schema["description"].string) : schema["title"].string
        if schema["type"].string == "boolean" {
            Picker(title, selection: Binding(get: { values[key] }, set: { var map = values.object; map[key] = $0; values = .object(map) })) {
                Text("선택하세요").tag(JSONValue.null); Text("허용 / 참").tag(JSONValue.bool(true)); Text("아니오 / 거짓").tag(JSONValue.bool(false))
            }
        } else if !schema["enum"].array.isEmpty {
            Picker(title, selection: Binding(get: { values[key] }, set: { var map = values.object; map[key] = $0; values = .object(map) })) {
                Text("선택하세요").tag(JSONValue.null)
                ForEach(schema["enum"].array, id: \.self) { value in Text(value.string.isEmpty ? value.pretty : value.string).tag(value) }
            }
        } else if ["object", "array"].contains(schema["type"].string) {
            TextField(title + " (JSON)", text: Binding(get: { jsonInputs[key] ?? (values[key].isNull ? "" : values[key].pretty) }, set: { raw in
                jsonInputs[key] = raw
                var map = values.object
                if raw.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { map.removeValue(forKey: key) }
                else if let data = raw.data(using: .utf8), let decoded = try? JSONDecoder().decode(JSONValue.self, from: data) { map[key] = decoded }
                else { map[key] = .string(raw) }
                values = .object(map)
            }), axis: .vertical).lineLimit(2...6)
        } else if schema["isSecret"].bool || schema["writeOnly"].bool || schema["format"].string == "password" {
            SecureField(title, text: stringBinding(key))
        } else if ["number", "integer"].contains(schema["type"].string) {
            TextField(title, text: Binding(get: { jsonInputs[key] ?? (values[key].isNull ? "" : values[key].pretty) }, set: { new in
                jsonInputs[key] = new
                var map = values.object
                if new.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { map.removeValue(forKey: key) }
                else if let number = Double(new), number.isFinite { map[key] = .number(number) }
                else { map[key] = .string(new) }
                values = .object(map)
            }))
        } else { TextField(title, text: stringBinding(key)) }
    }
    private func options(_ items: [JSONValue], binding: Binding<String>) -> some View {
        FlowOptions(items: items, selection: binding)
    }
}

@MainActor
private struct FlowOptions: View {
    let items: [JSONValue]
    @Binding var selection: String
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(items, id: \.self) { item in
                let label = item.object.isEmpty ? item.string : item["label"].string
                Button { selection = label } label: {
                    HStack(alignment: .top, spacing: 10) {
                        Image(systemName: selection == label ? "checkmark.circle.fill" : "circle")
                            .foregroundStyle(selection == label ? Color.accentColor : Color.secondary).padding(.top, 2)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(label).fixedSize(horizontal: false, vertical: true)
                            if !item["description"].string.isEmpty { Text(item["description"].string).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
                        }
                        Spacer(minLength: 0)
                    }.padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(selection == label ? Color.accentColor.opacity(0.08) : Color.clear, in: RoundedRectangle(cornerRadius: 8))
                        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(selection == label ? Color.accentColor.opacity(0.45) : Color(nsColor: .separatorColor).opacity(0.4)))
                }.buttonStyle(.plain).accessibilityLabel(label)
                    .accessibilityValue(selection == label ? "선택됨" : "선택 안 됨")
                    .accessibilityAddTraits(selection == label ? .isSelected : [])
            }
        }
    }
}

@MainActor
struct NativeUsageView: View {
    @Bindable var state: WorkbenchState
    @State private var minutes = 0
    @State private var calls = 0
    var body: some View {
        DisclosureGroup("사용량·실행 한도") {
            let usage = state.workflow["usage"]
            VStack(alignment: .leading, spacing: 8) {
                Text(usage.isNull ? "사용량 미확인" : state.job["stage_calls"].isNull ? "이전 작업 · 시간과 단계 횟수 미집계" : "실행 \(Int(usage["active_seconds"].double / 60))분 · 단계 시작 \(usage["calls"].int)회")
                if !usage.isNull { Text("관찰된 세션 \(usage["observed_calls"].isNull ? usage["calls"].int : usage["observed_calls"].int)회 · 하위 작업 시작 \(usage["subagents"]["started"].int) / 완료 \(usage["subagents"]["completed"].int) / 실패 \(usage["subagents"]["failed"].int)").font(.caption) }
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 20) { limitControls }
                    VStack(alignment: .leading, spacing: 6) { limitControls }
                }.controlSize(.small)
                NativeAsyncButton(title: "한도 저장") {
                    guard let id = state.selectedID else { return }
                    let submitted: JSONValue = ["minutes": .number(Double(minutes)), "calls": .number(Double(calls))]
                    await state.perform {
                        _ = try await state.mutate("/api/jobs/\(id)/limits", body: submitted)
                        if state.answerDrafts["limits:" + id] == submitted { state.saveLocalDraft("limits:" + id, value: .null) }
                    }
                }.disabled(state.busy)
                Text("0은 제한 없음입니다. 재개해도 누적 사용량은 초기화하지 않습니다.").font(.caption).foregroundStyle(.secondary)
                Text(usage["note"].string).font(.caption).foregroundStyle(.secondary)
                ForEach(usage["records"].array, id: \.self) { NativeJSONRow(title: $0["actor"].string + " · " + Date(timeIntervalSince1970: $0["at"].double).formatted(), value: $0["usage"]) }
                if usage["records"].array.isEmpty { Text("제공자 사용량 기록이 없습니다. 0으로 추정하지 않습니다.").font(.caption).foregroundStyle(.secondary) }
            }
        }.onAppear {
            let prior = state.answerDrafts["limits:" + (state.selectedID ?? "")]
            minutes = prior["minutes"].isNull ? state.job["limits"]["minutes"].int : (Int(prior["minutes"].string) ?? prior["minutes"].int)
            calls = prior["calls"].isNull ? state.job["limits"]["calls"].int : (Int(prior["calls"].string) ?? prior["calls"].int)
        }
        .onChange(of: minutes) { _, _ in save() }
        .onChange(of: calls) { _, _ in save() }
    }
    private func save() {
        guard let id = state.selectedID else { return }
        state.saveLocalDraft("limits:" + id, value: ["minutes": .number(Double(minutes)), "calls": .number(Double(calls))])
    }
    @ViewBuilder private var limitControls: some View {
        NativeCompactField("실행 시간 한도: \(minutes)분") { Stepper("실행 시간 한도", value: $minutes, in: 0...1440).fixedSize() }
        NativeCompactField("단계 시작 한도: \(calls)회") { Stepper("단계 시작 한도", value: $calls, in: 0...100).fixedSize() }
    }

}

func nativeQuotaRemaining(_ window: JSONValue, providerLevel: String = "", now: Double = Date().timeIntervalSince1970) -> Double? {
    guard providerLevel != "unknown", window["status"].string != "unknown",
          case .number(let used) = window["used_pct"], used.isFinite else { return nil }
    if !window["resets_at"].isNull {
        guard case .number(let reset) = window["resets_at"], reset.isFinite, reset >= 0 else { return nil }
        if reset > 0 && reset <= now { return nil }
    }
    return max(0, min(100, 100 - used))
}

func nativeDocumentWidth(_ preferred: CGFloat?, available: CGFloat) -> CGFloat {
    min(max(280, preferred ?? min(520, available * 0.44)), max(0, available - 328))
}

private func nativeQuotaUsedFraction(_ remaining: Double?) -> Double {
    remaining.map { (100 - $0) / 100 } ?? 0
}

private func nativeQuotaColor(_ remaining: Double) -> Color {
    remaining <= 10 ? .red : remaining <= 30 ? .orange : .blue
}

private func nativeQuotaPosition(_ index: Int, width: CGFloat, expanded: Bool) -> CGPoint {
    if expanded { return CGPoint(x: width * (index % 2 == 0 ? 0.25 : 0.75), y: 56 + CGFloat(index / 2) * 120) }
    let cell = (width - 12) / 4
    return CGPoint(x: cell * (CGFloat(index) + 0.5) + (index == 3 ? 12 : 0), y: 38)
}

#if CLAUDEX_CHECKS
func nativeQuotaSelfCheck() {
    precondition(nativeQuotaPosition(0, width: 200, expanded: true) == CGPoint(x: 50, y: 56))
    precondition(nativeQuotaPosition(3, width: 200, expanded: true) == CGPoint(x: 150, y: 176))
    precondition(nativeQuotaPosition(3, width: 200, expanded: false) == CGPoint(x: 176.5, y: 38))
    for width: CGFloat in [176, 216, 296] {
        let cell = (width - 12) / 4
        let positions = (0..<4).map { nativeQuotaPosition($0, width: width, expanded: false).x }
        precondition(abs(positions[1] - positions[0] - cell) < 0.01)
        precondition(abs(positions[3] - positions[2] - cell - 12) < 0.01)
        precondition(positions[0] >= 16 && width - positions[3] >= 16)
    }
    precondition(nativeQuotaUsedFraction(100) == 0)
    precondition(nativeQuotaUsedFraction(70) == 0.3)
    precondition(nativeQuotaUsedFraction(nil) == 0)
    precondition(nativeQuotaColor(31) == .blue)
    precondition(nativeQuotaColor(30) == .orange)
    precondition(nativeQuotaColor(11) == .orange)
    precondition(nativeQuotaColor(10) == .red)
    precondition(nativeDocumentWidth(nil, available: 1200) == 520)
    precondition(nativeDocumentWidth(100, available: 900) == 280)
    precondition(nativeDocumentWidth(1000, available: 900) == 572)
    precondition(nativeDocumentWidth(1000, available: 1200) == 872)
    precondition(nativeDocumentWidth(nil, available: 0) == 0)
    let now = 1_800_000_000.0
    let window: JSONValue = ["used_pct": 25, "resets_at": .number(now + 60), "status": "allowed"]
    precondition(nativeQuotaRemaining(window, now: now) == 75)
    precondition(nativeQuotaRemaining(window, providerLevel: "unknown", now: now) == nil)
    precondition(nativeQuotaRemaining(window, now: now + 60) == nil)
    for invalid: JSONValue in [.null, .string("25"), .bool(false), .number(.nan), .number(.infinity)] {
        var value = window; value["used_pct"] = invalid
        precondition(nativeQuotaRemaining(value, now: now) == nil)
    }
    for (used, remaining) in [(-10.0, 100.0), (0, 100), (100, 0), (110, 0)] {
        var value = window; value["used_pct"] = .number(used)
        precondition(nativeQuotaRemaining(value, now: now) == remaining)
    }
    var value = window; value["resets_at"] = .null
    precondition(nativeQuotaRemaining(value, now: now) == 75)
    value["status"] = "unknown"
    precondition(nativeQuotaRemaining(value, now: now) == nil)
}
#endif

private func nativeQuotaTime(_ value: JSONValue, compact: Bool = false) -> String? {
    guard case .number(let timestamp) = value, timestamp.isFinite, timestamp > 0 else { return nil }
    let date = Date(timeIntervalSince1970: timestamp)
    if compact {
        let parts = Calendar.current.dateComponents([.month, .day, .hour, .minute], from: date)
        return String(format: "%d/%d %02d:%02d", parts.month ?? 0, parts.day ?? 0, parts.hour ?? 0, parts.minute ?? 0)
    }
    return date.formatted(date: .numeric, time: .shortened)
}

@MainActor
struct NativeSidebarQuotaView: View {
    @Bindable var state: WorkbenchState
    @State private var expanded = false
    @State private var labelsVisible = true
    @State private var transitionID = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.nativeMotionPaused) private var motionPaused
    private let windows = [("claude", "5h", "Claude · 5시간"), ("claude", "7d", "Claude · 주간"),
                           ("claude", "7d-fable", "Claude · Fable 주간"), ("codex", "7d", "Codex · 주간")]
    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            VStack(spacing: 6) {
                Button(action: toggle) {
                    HStack {
                        Text("남은 한도").font(.caption).fontWeight(.medium)
                        Spacer()
                        Image(systemName: "chevron.down").font(.caption2).rotationEffect(.degrees(expanded ? 180 : 0))
                    }.contentShape(Rectangle())
                }
                .buttonStyle(.plain).accessibilityIdentifier("quotaDisclosure")
                .accessibilityLabel("남은 사용 한도 상세")
                .accessibilityValue(expanded ? "펼침" : "접힘")
                .accessibilityHint(expanded ? "상세 정보를 접습니다" : "리셋 시각과 관측 상태를 펼칩니다")
                Button(action: toggle) {
                    GeometryReader { geometry in
                        let width = geometry.size.width
                        let cell = (width - 12) / 4
                        ZStack(alignment: .topLeading) {
                            Text("Claude").font(.system(size: 10, weight: .medium))
                                .position(x: cell * 1.5, y: 6).opacity(!expanded && labelsVisible ? 1 : 0)
                            Text("Codex").font(.system(size: 10, weight: .medium))
                                .position(x: cell * 3.5 + 12, y: 6).opacity(!expanded && labelsVisible ? 1 : 0)
                            Rectangle().fill(Color(nsColor: .separatorColor))
                                .frame(width: 1, height: 48)
                                .position(x: cell * 3 + 6, y: 34).opacity(!expanded && labelsVisible ? 1 : 0)
                                .accessibilityHidden(true)
                            ForEach(windows.indices, id: \.self) { index in
                                quotaTile(windows[index], now: context.date.timeIntervalSince1970)
                                    .frame(width: expanded ? (width - 6) / 2 : cell,
                                           height: expanded ? 112 : 44, alignment: .top)
                                    .position(nativeQuotaPosition(index, width: width, expanded: expanded))
                            }
                        }
                    }.frame(height: expanded ? 232 : 60)
                }
                .buttonStyle(.plain).help(expanded ? "한도 상세 접기" : "한도 상세 펼치기")
                .accessibilityLabel(windows.map { item in
                    let provider = state.quota[item.0]
                    let window = provider["windows"].array.first { $0["window"].string == item.1 } ?? .null
                    let remaining = nativeQuotaRemaining(window, providerLevel: provider["level"].string, now: context.date.timeIntervalSince1970)
                    var label = item.2 + " " + (remaining.map { "\(Int($0.rounded()))퍼센트 남음" } ?? "미확인")
                    if expanded {
                        label += ", " + (nativeQuotaTime(window["resets_at"]).map { "리셋 " + $0 } ?? "리셋 시각 미확인")
                        label += ", " + (nativeQuotaTime(window["seen_at"].isNull ? provider["seen_at"] : window["seen_at"]).map { "관측 " + $0 } ?? "관측 시각 미확인")
                        label += ", " + quotaStatus(window, remaining: remaining, now: context.date.timeIntervalSince1970)
                    }
                    return label
                }.joined(separator: ", "))
                .accessibilityValue(expanded ? "펼침" : "접힘")
                if expanded {
                    NativeAsyncButton(title: "한도 새로고침", symbol: "arrow.clockwise") { await state.refreshQuota() }
                        .controlSize(.small).disabled(state.busy).transition(.opacity)
                }
            }
        }.accessibilityIdentifier("sidebarQuota")
    }
    private func toggle() {
        transitionID += 1
        let current = transitionID
        guard !reduceMotion && !motionPaused else { expanded.toggle(); labelsVisible = true; return }
        labelsVisible = false
        withAnimation(.easeInOut(duration: 0.3), completionCriteria: .logicallyComplete) {
            expanded.toggle()
        } completion: {
            guard current == transitionID else { return }
            withAnimation(.easeOut(duration: 0.1)) { labelsVisible = true }
        }
    }
    private func quotaStatus(_ window: JSONValue, remaining: Double?, now: Double) -> String {
        if remaining == nil {
            return window["resets_at"].double > 0 && window["resets_at"].double <= now ? "리셋 경과 · 미확인" : "미확인"
        }
        return ["rejected": "소진", "allowed_warning": "주의", "allowed": "정상"][window["status"].string] ?? "관측값"
    }
    private func quotaTile(_ item: (String, String, String), now: Double) -> some View {
        let provider = state.quota[item.0]
        let window = provider["windows"].array.first { $0["window"].string == item.1 } ?? .null
        let remaining = nativeQuotaRemaining(window, providerLevel: provider["level"].string, now: now)
        let reset = nativeQuotaTime(window["resets_at"], compact: true)
        let seenValue = window["seen_at"].isNull ? provider["seen_at"] : window["seen_at"]
        let seen = nativeQuotaTime(seenValue)
        let seenAge = seen.map { _ in Date(timeIntervalSince1970: seenValue.double).formatted(.relative(presentation: .numeric, unitsStyle: .abbreviated)) } ?? "관측 미확인"
        let status = quotaStatus(window, remaining: remaining, now: now)
        return VStack(spacing: 2) {
            ZStack {
                Circle().stroke(.secondary.opacity(0.18), lineWidth: 5)
                if let remaining, nativeQuotaUsedFraction(remaining) > 0 {
                    Circle().trim(from: 0, to: nativeQuotaUsedFraction(remaining))
                        .stroke(nativeQuotaColor(remaining), style: StrokeStyle(lineWidth: 5, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                }
                Text(remaining.map { "\(Int($0.rounded()))%" } ?? "—")
                    .font(.system(size: 15, weight: .semibold, design: .rounded)).monospacedDigit().foregroundStyle(.primary)
            }
            .frame(width: 54, height: 54)
            .compositingGroup()
            .scaleEffect(expanded ? 1 : 28.0 / 54.0)
            .frame(width: expanded ? 54 : 28, height: expanded ? 54 : 28).padding(2)
            VStack(spacing: 2) {
                Text(expanded ? item.2 : item.1 == "5h" ? "5시간" : item.1 == "7d-fable" ? "Fable" : "주간")
                    .font(.system(size: expanded ? 10 : 9, weight: expanded ? .semibold : .regular))
                    .foregroundStyle(expanded ? Color.primary : Color.secondary).lineLimit(1).minimumScaleFactor(0.75)
                if expanded {
                    Divider().padding(.horizontal, 6).padding(.vertical, 1)
                    Text(reset.map { "리셋 " + $0 } ?? "리셋 시각 미확인")
                        .help(nativeQuotaTime(window["resets_at"]).map { "리셋 " + $0 } ?? "리셋 시각 미확인")
                    Text(remaining == nil ? (window["resets_at"].double > 0 && window["resets_at"].double <= now ? "리셋 경과 · 재조회" : "조회 정보 없음") : status + (seen == nil ? "" : " · " + seenAge)).fontWeight(.medium)
                        .help(seen.map { "관측 " + $0 } ?? "관측 시각 미확인")
                }
            }.opacity(labelsVisible ? 1 : 0)
        }
        .font(.system(size: 10)).foregroundStyle(.secondary).multilineTextAlignment(.center)
        .lineLimit(1).minimumScaleFactor(0.75)
        .frame(maxWidth: .infinity, alignment: .top)
        .padding(expanded ? 4 : 0)
    }
}

@MainActor
struct NativeQuotaView: View {
    @Bindable var state: WorkbenchState
    var body: some View {
        DisclosureGroup("제공자 사용 한도") {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(["claude", "codex"], id: \.self) { provider in
                    let value = state.quota[provider]
                    Text(provider.capitalized).font(.headline)
                    if value.isNull || value["level"].string == "unknown" { Text("조회 정보 없음").foregroundStyle(.secondary) }
                    ForEach(value["windows"].array, id: \.self) { window in
                        let remaining = nativeQuotaRemaining(window, providerLevel: value["level"].string)
                        HStack {
                            Text(window["window"].string)
                            Text(remaining.map { "\(Int($0.rounded()))% 남음" } ?? "미확인")
                            if let reset = nativeQuotaTime(window["resets_at"]) { Text("리셋 " + reset).foregroundStyle(.secondary) }
                        }.font(.caption)
                    }
                }
                NativeAsyncButton(title: "한도 새로고침", symbol: "arrow.clockwise") { await state.refreshQuota() }.disabled(state.busy)
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

@MainActor
private struct NativeStageProgressView: View {
    let job: JSONValue
    private var stages: [(String,String)] {
        var list = [("baseline","기존 상태 확인")]
        if job["review"].string == "full" { list += [("plan","계획 작성"),("plan_review","계획 검토")] }
        list += [("work","작업 진행")]
        if job["review"].string != "none" { list += [("final_review","최종 검토")] }
        return list
    }
    var body: some View {
        DisclosureGroup(job["review"].string == "none" ? "작업 흐름" : "작업 흐름 · 최종 검토 \(job["final_review_count"].int)/\(job["final_review_limit"].isNull ? 2 : job["final_review_limit"].int)회") {
            VStack(alignment: .leading, spacing: 3) {
                ForEach(stages.indices, id: \.self) { index in
                    let item = stages[index]
                    let currentIndex = stages.firstIndex(where: { $0.0 == job["phase"].string }) ?? -1
                    let done = job["status"].string == "completed" || (item.0 == "plan_review" && job["plan_approved"].bool) || (item.0 == "work" && job["work_done"].bool) || (index < currentIndex && item.0 != "final_review")
                    Label(item.1 + " · " + (done ? "완료" : item.0 == job["phase"].string ? nativeStatus(job["status"].string) : "대기"), systemImage: done ? "checkmark.circle.fill" : item.0 == job["phase"].string ? "arrow.right.circle" : "circle")
                }
            }.font(.caption).frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

