#if CLAUDEX_CHECKS
import SwiftUI
import AppKit

struct NativeCheckFailure: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

@MainActor
func nativeRequire(_ condition: @autoclosure () -> Bool, _ message: String = "UI check failed", file: StaticString = #fileID, line: UInt = #line) throws {
    guard condition() else { throw NativeCheckFailure(message: "\(file):\(line): \(message)") }
}

// Runs only in the isolated --window-check fixture. Captures actual compositor windows.
@MainActor
extension Workbench {
    func runVisualChecks() async throws {
        guard fixtureURL != nil, ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_CHECK"] == "1" else { return }
        let folder = root.appendingPathComponent(".local/visual-checks", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        guard let workspaceWindow = window else { return }
        NSApp.appearance=NSAppearance(named:.aqua)
        let sample = state
        await sample.refresh()
        let dock = applicationDockMenu(NSApp)!
        try nativeRequire(dock.items.map(\.title) == ["작업실 열기", "새 작업…", "작업 검색"])
        try nativeRequire(dock.items[1].isEnabled == (sample.connected && !sample.showComposer))
        try nativeRequire(workspaceWindow.collectionBehavior.contains(.fullScreenPrimary))
        print("Dock commands and native full-screen eligibility passed")
        let first = ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE_JOB"] ?? sample.jobs[0].id
        await sample.selectJob(first)
        if let button = item.button, let mark = button.image {
            try nativeRequire(mark.isTemplate && mark.size.width == 18 && mark.size.height <= 18)
            if let bitmap = button.bitmapImageRepForCachingDisplay(in: button.bounds) {
                button.cacheDisplay(in: button.bounds, to: bitmap)
                try bitmap.representation(using: .png, properties: [:])?.write(to: folder.appendingPathComponent("menu-bar-brand.png"))
            }
            print("Menu bar uses the Workbench artwork as an 18pt template image")
        } else { throw NativeCheckFailure(message: "Workbench menu bar brand image is missing") }
        let completed = sample.detail, flow = sample.workflow
        let dialogWindow = NSWindow(contentRect: NSRect(x: 0,y: 0,width: 1250,height: 850), styleMask: [.titled,.closable,.miniaturizable,.resizable], backing: .buffered, defer: false)
        var testWindow = workspaceWindow
        dialogWindow.title = "Claudex Workbench · UI 검증"
        testWindow.isReleasedWhenClosed = false
        testWindow.toolbarStyle = .unifiedCompact
        testWindow.center()
        defer { dialogWindow.orderOut(nil) }
        var captures: [[String:Any]] = []
        func display<V:View>(_ view: V, width: CGFloat = 1250, height: CGFloat = 850) {
            testWindow = dialogWindow
            let host = NSHostingController(rootView: view)
            host.sizingOptions = []
            testWindow.contentViewController = host
            testWindow.minSize = NSSize(width: 320, height: 320)
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:width,height:height),display:true)
            testWindow.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
        }
        func capture(_ name:String, target:NSWindow? = nil, delay:Int = 450) async throws {
            let capturedWindow=target ?? testWindow
            capturedWindow.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
            try await Task.sleep(for:.milliseconds(delay))
            capturedWindow.displayIfNeeded()
            let file=folder.appendingPathComponent(name + ".png")
            let p=Process();p.executableURL=URL(fileURLWithPath:"/usr/sbin/screencapture")
            p.arguments=["-x","-o","-l\(capturedWindow.windowNumber)",file.path]
            try p.run();p.waitUntilExit()
            guard p.terminationStatus == 0, let image=NSImage(contentsOf:file),image.size.width>100 else {throw NSError(domain:"VisualCheck",code:1,userInfo:[NSLocalizedDescriptionKey:"Compositor capture failed: " + name])}
            captures.append(["name":name,"window":capturedWindow.windowNumber,"width":capturedWindow.frame.width,"height":capturedWindow.frame.height,"file":file.lastPathComponent])
            print("VISUAL " + name)
        }
        func press(_ label:String) async throws {
            guard nativeAXElements(testWindow.contentView as Any).contains(where: {
                (nativeAXText($0,"accessibilityLabel") == label || nativeAXText($0,"accessibilityTitle") == label || nativeAXText($0,"accessibilityIdentifier") == label) && nativeAXPress($0)
            }) else {
                let tree=nativeAXElements(testWindow.contentView as Any).map{["type":String(describing:type(of:$0)),"label":nativeAXText($0,"accessibilityLabel") ?? "","title":nativeAXText($0,"accessibilityTitle") ?? "","id":nativeAXText($0,"accessibilityIdentifier") ?? ""]}
                try JSONSerialization.data(withJSONObject:tree,options:.prettyPrinted).write(to:folder.appendingPathComponent("action-missing.json"))
                throw NSError(domain:"VisualCheck",code:2,userInfo:[NSLocalizedDescriptionKey:"Accessible action missing: " + label])
            }
            try await Task.sleep(for:.milliseconds(450))
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "small-polish" {
            let local = WorkbenchState(root:root.appendingPathComponent("polish"),fixtureBaseURL:fixtureURL)
            local.jobs = sample.jobs; local.detail = sample.detail; local.workflow = sample.workflow
            local.selectedID = first; local.connected = true; local.quota = sample.quota
            local.statusFilter = "completed"; local.projectFilter = sample.job["project"].string
            local.searchQuery = "Native"
            display(NativeWorkspaceView(state:local),width:1250,height:850)
            try await capture("polish-01-search")
            try await press("검색어 지우기")
            try nativeRequire(local.searchQuery.isEmpty && local.statusFilter == "completed" && local.projectFilter == sample.job["project"].string, "Clear search must preserve filters")
            let longProject = root.appendingPathComponent("프로젝트명이 길어도 사이드바 안에서 선택할 수 있는 합성 폴더").path
            local.jobs = local.jobs.map { job in var copy = job; copy.project = longProject; return copy }
            local.projectFilter = longProject
            try await press("jobFilters")
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:760,height:540),display:true)
            try await capture("polish-06-filters-narrow")
            let guidance = String(repeating:"합성 안내문입니다. 긴 설명의 전체 내용은 펼쳐서 읽고 복사할 수 있습니다. ",count:8)
            local.detail["guidance"] = ["text": .string(guidance)]
            display(NativeJobDetailView(state:local,showDocument:.constant(false)),width:760,height:650)
            try await capture("polish-02-guidance-compact")
            try await press("안내 전체 보기")
            try await capture("polish-03-guidance-expanded")
            try nativeRequire(local.detail["guidance"]["text"].string == guidance, "Disclosure must preserve full guidance")
            try await press("안내 접기")
            display(NativeSettingsView(state:sample),width:700,height:650)
            try await capture("polish-04-settings")
            NSApp.appearance=NSAppearance(named:.darkAqua)
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:620,height:650),display:true)
            try await capture("polish-05-settings-narrow-dark")
            NSApp.appearance=NSAppearance(named:.aqua)
            try JSONSerialization.data(withJSONObject:captures,options:.prettyPrinted).write(to:folder.appendingPathComponent("polish-manifest.json"))
            print("Search clearing preserves filters; guidance disclosure preserves content; compact settings captured")
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "compact-form" {
            display(NativeComposerView(state:sample),width:700,height:850)
            try await capture("compact-01-composer-700")
            if let scroll = nativeScrollViews(testWindow.contentView).max(by: { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }) {
                nativeWheel(scroll,delta:-650)
                try await capture("compact-02-models-limits-700")
            }
            display(NativeComposerView(state:sample),width:560,height:850)
            try await capture("compact-03-composer-560")
            NSApp.appearance=NSAppearance(named:.darkAqua)
            if let scroll = nativeScrollViews(testWindow.contentView).max(by: { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }) { nativeWheel(scroll,delta:-650) }
            try await capture("compact-04-models-limits-560-dark")
            NSApp.appearance=NSAppearance(named:.aqua)
            display(NativeSettingsView(state:sample),width:700,height:700)
            try await capture("compact-05-general-settings")
            try JSONSerialization.data(withJSONObject:captures,options:.prettyPrinted).write(to:folder.appendingPathComponent("compact-manifest.json"))
            print("Compact composer and settings captured at 700pt and 560pt")
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "reference-round2" {
            sample.projectFilter = sample.job["project"].string
            let project = sample.projectFilter
            sample.statusFilter = "completed"; sample.archiveFilter = "archived"
            testWindow.setFrame(NSRect(x:50,y:50,width:760,height:540),display:true)
            try await capture("round2-01-active-filters")
            try await press("상태: 완료 해제")
            try nativeRequire(sample.statusFilter == "all" && sample.projectFilter == project && sample.archiveFilter == "archived", "Removing one chip must preserve the other filters")
            try await press("프로젝트: " + project + " 해제")
            try await press("보관함 필터 해제")
            try nativeRequire(sample.projectFilter.isEmpty && sample.archiveFilter == "active" && !sample.visibleJobs.isEmpty)

            let file = root.appendingPathComponent("project/fixture.txt")
            let other = root.appendingPathComponent("project/한글 문서와 긴 이름을 가진 참고 자료.md")
            try "# Synthetic attachment\n\nLocal source remains unchanged.".write(to:other,atomically:true,encoding:.utf8)
            sample.draft.requiredFiles = file.path + "\n" + other.path
            sample.draft.project = project
            display(NativeComposerView(state:sample),width:760,height:850)
            try await capture("round2-02-new-task")
            try await capture("round2-03-file-attachments")
            try await press("fixture.txt 미리보기")
            try nativeRequire((previewView?.previewItem as? NSURL)?.path == file.path, "Quick Look must show the selected original file")
            if let previewWindow { try await capture("round2-04-local-quick-look",target:previewWindow); previewWindow.orderOut(nil) }
            try await press("fixture.txt 첨부 제거")
            try nativeRequire(!sample.draft.requiredFiles.contains(file.path) && sample.draft.requiredFiles.contains(other.path) && FileManager.default.fileExists(atPath:file.path), "Removing an attachment must preserve the original file and other attachments")
            try await capture("round2-05-file-removed")

            testWindow = workspaceWindow
            await sample.selectJob(first); sample.selectedTab = "result"
            testWindow.setFrame(NSRect(x:50,y:50,width:1250,height:850),display:true)
            try await capture("round2-06-result-files")
            try nativeRequire(nativeAXElements(testWindow.contentView as Any).contains { nativeAXText($0,"accessibilityLabel") == "fixture.md 열기" }, "Results must expose the filename and open action")
            guard let waiting = sample.jobs.first(where: { $0.status == "waiting" }) else { throw NativeCheckFailure(message:"Question fixture unavailable") }
            await sample.selectJob(waiting.id)
            guard let question = sample.selectedQuestions.first(where: { $0["question_type"].string == "questions" }) else { throw NativeCheckFailure(message:"Multiple choice fixture unavailable") }
            display(NativeQuestionView(state:sample,question:question).padding(24),width:640,height:540)
            try await capture("round2-07-question-empty")
            try await press("Small")
            try nativeRequire(sample.answerDrafts[question["id"].string]["values"]["scope"].string == "Small", "Selecting an answer must preserve its draft")
            try await capture("round2-08-question-selected")
            try nativeRequire(nativeAXElements(testWindow.contentView as Any).contains { nativeAXText($0,"accessibilityValue") == "선택됨" }, "Selection must be announced accessibly")
            NSApp.appearance=NSAppearance(named:.darkAqua)
            try await capture("round2-09-question-dark")
            NSApp.appearance=NSAppearance(named:.aqua)
            try JSONSerialization.data(withJSONObject:captures,options:.prettyPrinted).write(to:folder.appendingPathComponent("round2-manifest.json"))
            print("Active filter removal, attachment preview/removal, result files, question selection and draft persistence passed")
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "document-motion" {
            sample.selectedTab = "timeline"
            sample.documentPanelVisible = false
            testWindow.setFrame(NSRect(x:50,y:50,width:1250,height:850),display:true)
            try await Task.sleep(for:.seconds(1))
            guard let scroll = nativeScrollViews(testWindow.contentView).max(by: { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }) else { throw NativeCheckFailure(message:"Conversation unavailable") }
            let web = webView
            let sampler = Process()
            sampler.executableURL = URL(fileURLWithPath:"/usr/bin/sample")
            sampler.arguments = [String(ProcessInfo.processInfo.processIdentifier), "8", "-file", folder.appendingPathComponent("document.sample.txt").path]
            try sampler.run()
            var intervals: [Double] = []
            var widths: [Double] = []
            for cycle in 0..<6 {
                guard let button = nativeAXElements(testWindow as Any).first(where: { nativeAXText($0,"accessibilityIdentifier") == "toggleDocument" }) else { throw NativeCheckFailure(message:"Document toolbar unavailable") }
                _=nativeAXPress(button)
                var previous = ProcessInfo.processInfo.systemUptime
                for _ in 0..<22 {
                    try await Task.sleep(for:.milliseconds(16))
                    let now = ProcessInfo.processInfo.systemUptime
                    intervals.append((now-previous)*1000);previous=now
                    widths.append(scroll.contentView.bounds.width)
                }
                try nativeRequire(sample.documentPanelVisible == (cycle % 2 == 0), "Toolbar toggle must reach its requested state")
                if cycle == 0 { try await capture("01-open") }
            }
            for _ in 0..<100 {
                guard let button = nativeAXElements(testWindow as Any).first(where: { nativeAXText($0,"accessibilityIdentifier") == "toggleDocument" }) else { throw NativeCheckFailure(message:"Document toolbar unavailable") }
                _=nativeAXPress(button)
                try await Task.sleep(for:.milliseconds(20))
            }
            try await Task.sleep(for:.milliseconds(500))
            try nativeRequire(!sample.documentPanelVisible,"Even rapid toggles must finish closed")
            try nativeRequire(webView === web,"Toggling must preserve the WebKit instance")
            try await capture("02-rapid-toggle-closed")
            try nativeRequire(Set(widths).count <= 4, "Document motion must not animate conversation layout widths")
            // Reverse an in-flight transition, including menu and close-button callers.
            NotificationCenter.default.post(name: Notification.Name("ClaudexToggleDocument"), object: nil)
            try await capture("03-opening", delay: 60)
            sample.documentPanelVisible = false
            try await Task.sleep(for:.milliseconds(40))
            NotificationCenter.default.post(name: Notification.Name("ClaudexToggleDocument"), object: nil)
            try await capture("04-reversed-open", delay: 350)
            try nativeRequire(sample.documentPanelVisible)
            testWindow.appearance=NSAppearance(named:.darkAqua)
            testWindow.setFrame(NSRect(x:50,y:50,width:760,height:540),display:true)
            try await capture("05-narrow-dark-document")
            try await press("대화로 돌아가기")
            try nativeRequire(!sample.documentPanelVisible)
            try await capture("06-narrow-dark-conversation")
            try nativeRequire(webView === web,"Narrow-window roundtrip must preserve WebKit")
            let sorted=intervals.sorted()
            let report: [String:Any] = ["intervals_ms":intervals,"widths":widths,"p95_ms":sorted[Int(Double(sorted.count)*0.95)],"max_ms":sorted.last!,"over_33ms":intervals.filter{$0>33}.count,"rapid_toggles":100,"web_preserved":true]
            try JSONSerialization.data(withJSONObject:report,options:.prettyPrinted).write(to:folder.appendingPathComponent("document-timing.json"))
            print("Document motion p95=\(sorted[Int(Double(sorted.count)*0.95)]) max=\(sorted.last!) over33=\(intervals.filter{$0>33}.count); rapid toggles passed")
            if sampler.isRunning { sampler.terminate() }
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "scroll-profile" {
            sample.showDocument(.null)
            sample.documentPanelVisible = false
            sample.selectedTab = "timeline"
            testWindow.setFrame(NSRect(x:50,y:50,width:1250,height:850),display:true)
            try await Task.sleep(for:.seconds(1))
            guard let scroll = nativeScrollViews(testWindow.contentView).max(by: { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }), let document = scroll.documentView else { throw URLError(.cannotDecodeContentData) }
            nativeWheel(scroll, delta: Int32(max(0, scroll.contentView.bounds.origin.y - 5000)))
            try await Task.sleep(for:.milliseconds(500))
            let sampler = Process()
            sampler.executableURL = URL(fileURLWithPath:"/usr/bin/sample")
            sampler.arguments = [String(ProcessInfo.processInfo.processIdentifier), "6", "-file", folder.appendingPathComponent("scroll.sample.txt").path]
            try sampler.run()
            var intervals: [Double] = []
            var offsets: [Double] = []
            var previous = ProcessInfo.processInfo.systemUptime
            for step in 0..<360 {
                nativeWheel(scroll, delta: step % 120 < 60 ? -45 : 45)
                try await Task.sleep(for:.milliseconds(16))
                let now = ProcessInfo.processInfo.systemUptime
                intervals.append((now - previous) * 1000); previous = now
                offsets.append(scroll.contentView.bounds.origin.y)
            }
            if sampler.isRunning { sampler.terminate() }
            let sorted = intervals.sorted()
            let report: [String:Any] = ["intervals_ms": intervals, "p50_ms": sorted[sorted.count/2], "p95_ms": sorted[Int(Double(sorted.count)*0.95)], "max_ms": sorted.last!, "over_33ms": intervals.filter{$0>33}.count, "min_offset": offsets.min()!, "max_offset": offsets.max()!, "document_height": document.frame.height, "events": sample.events.count]
            try JSONSerialization.data(withJSONObject:report,options:.prettyPrinted).write(to:folder.appendingPathComponent("scroll-timing.json"))
            try await capture("scroll-profile")
            print("Scroll event-loop timing: p50=\(sorted[180]) p95=\(sorted[342]) max=\(sorted.last!) >33ms=\(intervals.filter{$0>33}.count)")
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "ui-polish" {
            sample.selectedTab = "timeline"
            sample.documentRequest = .null
            sample.documentPanelVisible = false
            try await Task.sleep(for:.milliseconds(200))
            sample.detail["job"]["status"] = "failed"
            sample.detail["job"]["phase"] = "work"
            sample.detail["job"]["final_review_count"] = 0
            sample.detail["job"]["review_stalled"] = false
            sample.detail["extend_available"] = true
            sample.detail["guidance"] = ["text":"작업 상태와 결과를 확인하고 이어서 실행하거나 보완 검토를 시작할 수 있습니다."]
            testWindow.setFrame(NSRect(x:50,y:50,width:1250,height:850),display:true)
            try await capture("01-polished-header")
            testWindow.setFrame(NSRect(x:50,y:50,width:760,height:540),display:true)
            try await capture("02-narrow-header")
            try nativeRequire(testWindow.frame.size == NSSize(width:760,height:540))
            if let scroll = nativeScrollViews(testWindow.contentView).max(by: { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }) {
                print("Narrow conversation viewport: \(scroll.contentSize.height)")
                try nativeRequire(scroll.contentSize.height >= 100, "Header leaves insufficient conversation space")
            }
            try await press("실행 실패 · 작업 진행")
            try await capture("03-narrow-execution-settings")
            try await press("실행 실패 · 작업 진행")
            NSApp.appearance = NSAppearance(named:.darkAqua)
            testWindow.appearance = NSAppearance(named:.darkAqua)
            try await capture("04-narrow-dark")
            sample.showDocument(["kind":"markdown", "job":.string(first), "text":"# 합성 문서\n\n좁은 창에서는 문서에 집중하고 대화 입력은 비활성화됩니다."])
            try await capture("05-narrow-document")
            try await press("대화로 돌아가기")
            try await capture("06-return-to-conversation")
            try JSONSerialization.data(withJSONObject:captures,options:.prettyPrinted).write(to:folder.appendingPathComponent("manifest.json"))
            print("Compact header, execution settings, narrow document and dark appearance passed")
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "pins-donuts" {
            sample.togglePin(first)
            try nativeRequire(sample.visibleJobs.first?.id == first)
            try await capture("01-pinned-job")
            let preview = WorkbenchState(root: root)
            let now = Date().timeIntervalSince1970
            func window(_ key: String, _ used: Double) -> JSONValue {
                ["window": .string(key), "used_pct": .number(used), "seen_at": .number(now), "resets_at": .number(now + 7200), "status": "allowed"]
            }
            preview.quota = ["claude": ["windows": .array([window("5h", 28), window("7d", 80), window("7d-fable", 95)])], "codex": ["windows": .array([window("7d", 0)])]]
            display(NativeSidebarQuotaView(state: preview).padding(12), width: 320, height: 350)
            try await capture("02-donut-compact")
            guard let disclosure = nativeAXElements(testWindow.contentView as Any).first(where: { nativeAXText($0, "accessibilityLabel") == "남은 사용 한도 상세" }), nativeAXPress(disclosure) else { throw NativeCheckFailure(message: "Quota disclosure is missing") }
            try await capture("03-donut-opening", delay: 100)
            try await capture("04-donut-expanded")
            try nativeRequire(nativeScrollViews(testWindow.contentView).isEmpty)
            try nativeRequire(nativeAXPress(disclosure))
            try await capture("05-donut-closing", delay: 100)
            try await capture("06-donut-collapsed")
            display(NativeSettingsView(state: preview), width: 760, height: 650)
            try await capture("07-recovery-notification-setting")
            try JSONSerialization.data(withJSONObject: captures, options: .prettyPrinted).write(to: folder.appendingPathComponent("manifest.json"))
            print("Pinned row, compact/opening/expanded/closing donut with percentages and recovery setting captured")
            return
        }
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "sidebar-ux" {
            let now = Date().timeIntervalSince1970
            func quotaWindow(_ key: String, _ used: Double) -> JSONValue {
                ["window": .string(key), "used_pct": .number(used), "resets_at": .number(now + 7200), "seen_at": .number(now), "status": "allowed"]
            }
            sample.quota = ["claude": ["windows": .array([quotaWindow("5h", 28), quotaWindow("7d", 61), quotaWindow("7d-fable", 95)])], "codex": ["windows": .array([quotaWindow("7d", 42)])]]
            sample.documentRequest = .null
            func checkSidebarScrollers() throws {
                guard let root = testWindow.contentView else { throw NativeCheckFailure(message: "Missing test window") }
                let sidebarScrolls = nativeScrollViews(root).filter { $0.documentView is NSTableView }
                try nativeRequire(!sidebarScrolls.isEmpty, "The job list must remain scrollable")
                for scroll in sidebarScrolls {
                    let indicators = [scroll.verticalScroller, scroll.horizontalScroller].compactMap { $0 }
                    let visible = indicators.filter { !$0.isHiddenOrHasHiddenAncestor && $0.alphaValue > 0 && $0.frame.width > 0 && $0.frame.height > 0 }
                    if !visible.isEmpty { print("Unexpected sidebar scroller:", visible.map { "\($0.frame) hidden=\($0.isHidden) alpha=\($0.alphaValue)" }) }
                    try nativeRequire(visible.isEmpty, "Sidebar indicators must stay absent during quota animation")
                }
            }
            func toggleAndSample() async throws {
                guard let disclosure = nativeAXElements(testWindow.contentView as Any).first(where: { nativeAXText($0, "accessibilityLabel") == "남은 사용 한도 상세" }), nativeAXPress(disclosure) else { throw URLError(.cannotDecodeContentData) }
                for _ in 0..<24 {
                    try await Task.sleep(for: .milliseconds(16))
                    try checkSidebarScrollers()
                }
            }
            testWindow.setFrame(NSRect(x: testWindow.frame.minX, y: testWindow.frame.minY, width: 1250, height: 850), display: true)
            try await capture("01-sidebar-compact")
            try await toggleAndSample()
            try await capture("02-sidebar-expanded")
            try await toggleAndSample()
            try await toggleAndSample()
            testWindow.setFrame(NSRect(x: testWindow.frame.minX, y: testWindow.frame.minY, width: 760, height: 540), display: true)
            try await capture("03-sidebar-expanded-narrow")
            try await toggleAndSample()
            try await toggleAndSample()
            NSApp.appearance = NSAppearance(named: .darkAqua)
            try await capture("04-sidebar-dark")
            sample.statusFilter = "failed"
            try await capture("05-sidebar-filter-empty")
            try await press("검색·필터 초기화")
            try nativeRequire(sample.statusFilter == "all" && sample.projectFilter.isEmpty && sample.archiveFilter == "active" && !sample.visibleJobs.isEmpty)
            sample.searchQuery = "SYNTHETIC-NO-MATCH"
            await sample.search(sample.searchQuery)
            try await capture("06-sidebar-search-empty")
            try await press("검색·필터 초기화")
            try nativeRequire(sample.searchQuery.isEmpty && !sample.visibleJobs.isEmpty)
            display(NativeSidebarQuotaView(state: sample).environment(\.nativeMotionPaused, true).padding(12), width: 320, height: 350)
            try await press("남은 사용 한도 상세")
            try nativeRequire(nativeScrollViews(testWindow.contentView).isEmpty, "Fixed-size quota content must not create a scroll view")
            try await capture("07-quota-motion-paused")
            try JSONSerialization.data(withJSONObject: captures, options: .prettyPrinted).write(to: folder.appendingPathComponent("manifest.json"))
            print("Sidebar scroll indicators absent throughout 120 animation samples; empty/filter/search reset and paused-motion quota passed")
            return
        }
        // Focused regression for the sidebar disclosure and narrow WebKit table layout.
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "quota-table" {
            let now = Date().timeIntervalSince1970
            func quotaWindow(_ key:String, _ used:Double) -> JSONValue {
                ["window":.string(key),"used_pct":.number(used),"resets_at":.number(now+7200),"seen_at":.number(now),"status":"allowed"]
            }
            sample.quota = ["claude":["windows":.array([quotaWindow("5h",28),quotaWindow("7d",61),quotaWindow("7d-fable",95)])],"codex":["windows":.array([quotaWindow("7d",42)])]]
            sample.documentRequest = .null
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:1250,height:850),display:true)
            try await capture("01-quota-compact")
            guard let disclosure = nativeAXElements(testWindow.contentView as Any).first(where:{nativeAXText($0,"accessibilityLabel") == "남은 사용 한도 상세"}), nativeAXPress(disclosure) else {throw URLError(.cannotDecodeContentData)}
            try await capture("01b-quota-opening",delay:70)
            try await capture("02-quota-expanded")
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:760,height:540),display:true)
            try await capture("03-quota-narrow")
            try nativeRequire(testWindow.frame.width == 760 && testWindow.frame.height == 540)
            try await press("남은 사용 한도 상세")
            try await capture("03b-quota-compact-narrow")
            NSApp.appearance=NSAppearance(named:.darkAqua);testWindow.appearance=NSAppearance(named:.darkAqua)
            try await capture("03c-quota-compact-dark")
            NSApp.appearance=NSAppearance(named:.aqua);testWindow.appearance=NSAppearance(named:.aqua)
            sample.quota = ["claude":["windows":.array([quotaWindow("5h",0),["window":"7d","used_pct":99,"resets_at":.number(now-1)]])]]
            try await capture("04-quota-unknown-expired")
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:1250,height:850),display:true)
            let table = "# 표 가독성 확인\n\n| 항목 | 검토 내용 | 확인 결과 | 다음 단계 | 근거 자료 | 비고 |\n| --- | --- | --- | --- | --- | --- |\n| 비교 항목 A | 한글 어절과 긴 설명이 자연스럽게 이어집니다. | 123.45 | 자료를 확인한 뒤 수정합니다. | source-reference.md | 마지막 열 확인 |\n| 비교 항목 B | 이 표는 좁은 문서 패널 안에서 가로로 스크롤합니다. | 0.75 | 추가 검토가 필요합니다. | reference.md | 전체 내용 유지 |"
            sample.showDocument(["kind":"markdown","job":.string(first),"text":.string(table),"name":"표 가독성 확인"])
            try await capture("05-table-side-pane")
            guard let web = webView else { throw URLError(.cannotDecodeContentData) }
            func descendants(_ view:NSView) -> [NSView] { [view] + view.subviews.flatMap(descendants) }
            guard let root=testWindow.contentView, let handle=descendants(root).first(where:{String(reflecting:type(of:$0)).contains("NativeDocumentResizeHandle.Handle")}) else { throw URLError(.cannotDecodeContentData) }
            try nativeRequire(abs(handle.bounds.width-8)<1 && handle.bounds.height>100)
            for x in [CGFloat(0.5),CGFloat(4),CGFloat(7.5)] {
                let point=handle.convert(NSPoint(x:x,y:handle.bounds.midY),to:root)
                try nativeRequire(root.hitTest(point) === handle,"Divider must own its entire hit area")
            }
            let start=handle.convert(NSPoint(x:4,y:handle.bounds.midY),to:nil), previousWidth=web.frame.width
            func dragEvent(_ kind:NSEvent.EventType,_ x:CGFloat) -> NSEvent {
                NSEvent.mouseEvent(with:kind,location:NSPoint(x:x,y:start.y),modifierFlags:[],timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:testWindow.windowNumber,context:nil,eventNumber:0,clickCount:1,pressure:1)!
            }
            handle.mouseDown(with:dragEvent(.leftMouseDown,start.x))
            handle.mouseDragged(with:dragEvent(.leftMouseDragged,start.x-80))
            handle.mouseUp(with:dragEvent(.leftMouseUp,start.x-80))
            try await Task.sleep(for:.milliseconds(400))
            try nativeRequire(abs(web.frame.width-previousWidth-80)<2,"Divider drag must resize the existing document view")
            try await capture("05b-resized-document")
            handle.cursorUpdate(with:dragEvent(.mouseMoved,start.x))
            try nativeRequire(NSCursor.current == NSCursor.resizeLeftRight,"Divider must display horizontal resize cursor")
            let hidden = try await web.evaluateJavaScript("getComputedStyle(document.querySelector('.table-scrollbar')).opacity") as? String
            try nativeRequire(hidden == "0")
            _ = try await web.evaluateJavaScript("document.querySelector('.table-scrollbar').focus();document.querySelector('.table-scrollbar').scrollLeft=180;null")
            try await Task.sleep(for:.milliseconds(250))
            let moved = try await web.evaluateJavaScript("document.querySelector('.table-scroll').scrollLeft === 180 && !document.querySelector('.table-frame button') && getComputedStyle(document.querySelector('.table-scrollbar')).opacity === '1'") as? Bool
            try nativeRequire(moved == true,"Scrollbar must reveal on focus and move table without buttons")
            try await capture("05c-table-scrollbar")
            _ = try await web.evaluateJavaScript("document.querySelector('.table-scroll').scrollLeft=0;null")
            try await Task.sleep(for:.milliseconds(100))
            let returned = try await web.evaluateJavaScript("document.querySelector('.table-scrollbar').scrollLeft === 0") as? Bool
            try nativeRequire(returned == true,"Table scrolling must update scrollbar position")
            print("Divider cursor and drag; hover scrollbar bidirectional synchronization passed")
            let measurements = try await web.evaluateJavaScript("""
            (()=>{const s=document.querySelector('.table-scroll'),t=s?.querySelector('table');if(!s||!t)return {};s.scrollLeft=s.scrollWidth;return {pageWidth:document.documentElement.clientWidth,pageContent:document.documentElement.scrollWidth,container:s.clientWidth,table:t.offsetWidth,minCell:Math.min(...Array.from(t.querySelectorAll('td,th'),c=>c.offsetWidth)),rows:t.rows.length,columns:t.rows[0].cells.length,scrollLeft:s.scrollLeft,keepWords:getComputedStyle(t.querySelector('td')).wordBreak,lastColumn:t.innerText.includes('마지막 열 확인')};})()
            """) as? [String:Any] ?? [:]
            let number: (String)->Double = { (measurements[$0] as? NSNumber)?.doubleValue ?? 0 }
            try nativeRequire(number("minCell") >= 150 && number("table") > number("container") && number("scrollLeft") > 0,"Narrow tables need readable horizontally scrolling columns")
            try nativeRequire(number("pageContent") <= number("pageWidth")+1 && number("columns") == 6 && number("rows") == 3 && measurements["lastColumn"] as? Bool == true,"Table content must remain intact without page overflow")
            try nativeRequire(measurements["keepWords"] as? String == "keep-all")
            try JSONSerialization.data(withJSONObject:measurements,options:.prettyPrinted).write(to:folder.appendingPathComponent("table-layout.json"))
            try await capture("06-table-last-column")
            testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:760,height:540),display:true)
            try await capture("07-table-narrow")
            NSApp.appearance=NSAppearance(named:.darkAqua);testWindow.appearance=NSAppearance(named:.darkAqua)
            try await capture("08-table-dark")
            try await press("대화로 돌아가기")
            try await press("남은 사용 한도 상세")
            try await capture("09-quota-dark-expanded")
            try JSONSerialization.data(withJSONObject:captures,options:.prettyPrinted).write(to:folder.appendingPathComponent("manifest.json"))
            print("Focused quota disclosure and readable table layout passed. Captures: \(captures.count)")
            return
        }
        if let window { try await capture("00-real-scene-window",target:window) }
        showPreview(Data("Quick Look 합성 텍스트 검증".utf8),name:"fixture.txt")
        if let previewWindow { try await capture("00b-quick-look",target:previewWindow); previewWindow.orderOut(nil) }
        if let report=testReportURL {
            let bytes=try Data(contentsOf:report)
            try bytes.write(to:folder.appendingPathComponent("pagination-fixture.pdf"))
            showPreview(bytes,name:"pagination.pdf")
            try await Task.sleep(for:.seconds(2))
            if let previewWindow { try await capture("00c-pdf-preview",target:previewWindow); previewWindow.orderOut(nil) }
        }
        sample.showDocument(.null)
        workspaceWindow.setFrame(NSRect(x:50,y:50,width:1250,height:850),display:true)
        workspaceWindow.makeKeyAndOrderFront(nil)
        print("Layout window=\(testWindow.frame) content=\(testWindow.contentView?.frame ?? .zero) layout=\(testWindow.contentLayoutRect) safe=\(String(describing:testWindow.contentView?.safeAreaInsets))")
        try await capture("01-conversation-light")
        if let scroll=nativeScrollViews(testWindow.contentView).max(by:{($0.documentView?.frame.height ?? 0)<($1.documentView?.frame.height ?? 0)}),let document=scroll.documentView,document.frame.height>scroll.contentSize.height+200 {
            nativeWheel(scroll,delta:Int32(max(1,scroll.contentView.bounds.origin.y-200)))
            try await Task.sleep(for:.milliseconds(350))
            let before=scroll.contentView.bounds.origin.y
            sample.detail["events"] = .array(sample.events + [["id":8000,"kind":"message","actor":"codex","text":"과거 대화를 읽는 중 도착한 합성 메시지입니다.","at":1]])
            try await Task.sleep(for:.milliseconds(400))
            try nativeRequire(abs(scroll.contentView.bounds.origin.y-before)<4,"A new message stole the reading position")
            try await capture("01b-new-message-preserves-reading")
            try await press("새 메시지")
            try await capture("01c-new-message-jump")
            print("Actual NSScrollView reading position preserved for new message")
            nativeWheel(scroll,delta:Int32(max(1,scroll.contentView.bounds.origin.y-300)))
            try await Task.sleep(for:.milliseconds(250))
            let previousHeight=document.frame.height,previousOffset=scroll.contentView.bounds.origin.y,previousCount=sample.events.count
            let clip=scroll.accessibilityFrame()
            let anchors=nativeAXElements(scroll).compactMap { node -> (String,CGFloat)? in
                guard let text=nativeAXText(node,"accessibilityValue"),text.contains("검증용 이전 대화"),let frame=nativeAXFrame(node),frame.minY>=clip.minY,frame.maxY<=clip.maxY else {return nil}
                return (text,frame.maxY)
            }.sorted{$0.1 > $1.1}
            guard let readingAnchor=anchors.first else {throw NSError(domain:"VisualCheck",code:7,userInfo:[NSLocalizedDescriptionKey:"No visible history reading anchor"])}
            try await capture("01d-before-older-history")
            try await press("이전 기록 더 보기")
            for _ in 0..<30 {
                if sample.events.count>previousCount { break }
                try await Task.sleep(for:.milliseconds(100))
            }
            try await Task.sleep(for:.milliseconds(300))
            try nativeRequire(sample.events.count>previousCount,"Older history must load")
            let expected=previousOffset+document.frame.height-previousHeight
            let drift=abs(scroll.contentView.bounds.origin.y-expected)
            print("Older-history viewport drift: \(drift)")
            try await capture("01e-older-history-preserves-reading")
            let restoredFrame=nativeAXElements(scroll).first(where:{nativeAXText($0,"accessibilityValue")==readingAnchor.0}).flatMap{nativeAXFrame($0)}
            let anchorDrift=restoredFrame.map{abs($0.maxY-readingAnchor.1)} ?? .infinity
            print("Visible message anchor drift after history: \(anchorDrift)")
            try nativeRequire(anchorDrift<16,"Older history moved the visible message anchor")
            sample.detail["events"] = .array(sample.events + [["id":8001,"kind":"message","actor":"codex","text":"문서 보기 전 대화 끝으로 이동하는 합성 메시지입니다.","at":2]])
            try await Task.sleep(for:.milliseconds(350))
            try await press("새 메시지")
            try await capture("01f-history-return-to-latest")
        } else {throw NSError(domain:"VisualCheck",code:3,userInfo:[NSLocalizedDescriptionKey:"Conversation scroll view unavailable for position test"])}
        NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
        try await capture("02-conversation-dark")
        NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        sample.showDocument(["kind":"markdown","job":.string(first),"text":sample.job["result"]])
        try await capture("03-document-beside-conversation")
        testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:760,height:540),display:true)
        try await capture("04-narrow-document")
        try nativeRequire(testWindow.frame.width == 760 && testWindow.frame.height == 540, "Minimum window size must be exactly 760 x 540")
        try await press("대화로 돌아가기")
        try await capture("05-narrow-conversation")
        if let scroll=nativeScrollViews(testWindow.contentView).max(by:{($0.documentView?.frame.height ?? 0)<($1.documentView?.frame.height ?? 0)}),let document=scroll.documentView {
            let distance=document.frame.height-scroll.contentView.bounds.maxY
            print("Conversation distance from bottom after document roundtrip: \(distance)")
            try nativeRequire(distance<100,"Document roundtrip lost the conversation reading position")
        }
        testWindow.setFrame(NSRect(x:testWindow.frame.minX,y:testWindow.frame.minY,width:1250,height:850),display:true)
        if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "performance" {
            try JSONSerialization.data(withJSONObject:captures,options:.prettyPrinted).write(to:folder.appendingPathComponent("manifest.json"))
            print("Performance regression: new messages, history anchors, dark mode and document roundtrip passed")
            return
        }
        sample.searchQuery="검증"; sample.searchMatches=[["id":.string(first),"snippet":"검증용 검색 결과","field":"request"]]
        try await capture("06-search")
        try await press("jobFilters")
        try await capture("06b-filters-expanded")
        sample.searchQuery="";sample.searchMatches=[];sample.archiveFilter="archived"
        try await capture("07-archive-empty")
        sample.archiveFilter="active";sample.selectedID=nil
        try await capture("08-empty-selection")
        sample.selectedID=first
        for status in ["queued","running","waiting","stopping","completed","failed","blocked","interrupted"] {
            sample.detail=completed;sample.detail["job"]["status"] = .string(status)
            sample.detail["job"]["phase"] = .string(status == "completed" ? "done":"work")
            sample.detail["events"] = .array(sample.events + [["id":9000,"kind":"execution","actor":"claude","model":"fable","at":.number(Date().timeIntervalSince1970)]])
            try await capture("09-status-"+status)
            if status == "running" {
                try await capture("10-motion-claude-next")
                sample.detail["events"] = .array(sample.events + [["id":9001,"kind":"execution","actor":"codex","model":"gpt-6.1-sol","at":.number(Date().timeIntervalSince1970)]])
                try await capture("11-motion-codex")
                try await Task.sleep(for:.seconds(1.8))
                try await capture("12-motion-codex-next")
                sample.detail["events"] = .array(sample.events + [["id":9002,"kind":"message","actor":"codex","text":"새 메시지 등장과 스크롤 유지 검증입니다.","at":.number(Date().timeIntervalSince1970)]])
                try await capture("13-new-message")
            }
        }
        sample.detail=completed;sample.workflow=flow
        sample.error="합성 작업 오류 · 연결이 복구돼도 확인할 수 있어야 합니다."
        sample.recordConnectionFailure("합성 연결 끊김 · 다시 연결하는 중입니다.")
        try await capture("14-disconnected")
        sample.recordConnectionSuccess()
        try nativeRequire(sample.connectionError == nil && sample.error != nil)
        try await capture("15-reconnected-action-error-retained")
        sample.error=nil
        for tab in ["review","changes","result"] {
            sample.selectedTab=tab
            try await capture("16-tab-"+tab)
            NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
            testWindow.setFrame(NSRect(x:50,y:50,width:760,height:540),display:true)
            try await capture("16-narrow-dark-"+tab)
            NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
            testWindow.setFrame(NSRect(x:50,y:50,width:1250,height:850),display:true)
            if tab == "changes" {
                try await press("변경·백업 확인")
                try await press("현재 근거 버전 확인")
                try await capture("17-changes-evidence-loaded")
            }
        }
        sample.selectedTab="timeline";sample.showDocument(.null)
        let waiting=sample.jobs.first(where:{$0.status == "waiting"})!
        await sample.selectJob(waiting.id)
        display(ScrollView { VStack(spacing:16) { ForEach(sample.selectedQuestions,id:\.self) { NativeQuestionView(state:sample,question:$0) } }.padding(24) },width:760,height:800)
        try await capture("18-question-forms")
        NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
        testWindow.setFrame(NSRect(x:50,y:50,width:700,height:540),display:true)
        try await capture("18b-question-forms-narrow-dark")
        NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        sample.saveInstructionDraft(waiting.id,text:"시각 검증용 다음 단계 지시")
        display(NativeConversationComposer(state:sample).padding(20),width:760,height:540)
        try await capture("18c-instruction-draft")
        try await press("다음 단계에 전달")
        for _ in 0..<30 {
            if sample.instructionDrafts[waiting.id].string.isEmpty { break }
            try await Task.sleep(for:.milliseconds(100))
        }
        try nativeRequire(sample.instructionDrafts[waiting.id].string.isEmpty,"Successful queued instruction must clear only its submitted draft")
        await sample.selectJob(first)
        sample.followupDrafts[first+":supplement"]=["request":"취소 후에도 보존할 후속 요청"]
        display(NativeConversationComposer(state:sample).padding(20),width:760,height:540)
        try await Task.sleep(for:.milliseconds(300))
        try await press("후속 작업 설정")
        guard let followupSheet=testWindow.attachedSheet else { throw NSError(domain:"VisualCheck",code:4) }
        try await capture("18d-followup-seeded-sheet",target:followupSheet)
        if let cancel=nativeAXElements(followupSheet.contentView as Any).first(where:{nativeAXText($0,"accessibilityLabel")=="취소" || nativeAXText($0,"accessibilityTitle")=="취소"}) { _=nativeAXPress(cancel) }
        try await Task.sleep(for:.milliseconds(300))
        try nativeRequire(sample.followupDrafts[first+":supplement"]?["request"].string == "취소 후에도 보존할 후속 요청")
        print("Instruction submit and followup-sheet cancellation preserve draft semantics")
        sample.draft.project=sample.job["project"].string
        sample.draft.request="네이티브 화면을 검증하는 합성 요청입니다."
        display(NativeComposerView(state:sample),width:800,height:850)
        try await capture("19-new-job")
        NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
        testWindow.setFrame(NSRect(x:50,y:50,width:700,height:540),display:true)
        try await capture("19b-new-job-narrow-dark")
        NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        sample.draft.request=""
        try await press("작업 시작")
        try await capture("20-new-job-empty-validation")
        let picker=filePanel("required-files")
        picker.beginSheetModal(for:testWindow){_ in}
        try await capture("20b-file-picker",target:picker)
        picker.cancel(nil)
        try await Task.sleep(for:.milliseconds(200))
        for purpose in ["supplement","fix","recheck"] {
            display(WFFollowupView(state:sample,jobID:first,purpose:purpose),width:760,height:700)
            try await capture("21-followup-"+purpose)
            NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
            testWindow.setFrame(NSRect(x:50,y:50,width:700,height:540),display:true)
            try await capture("21-narrow-dark-"+purpose)
            NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        }
        let comparison:JSONValue=["note":"합성 수정 전후 결과", "before":["id":.string(first),"title":"이전 결과","result":"이전 문장의 확인 범위입니다."],"after":["id":.string(first),"title":"보완 결과","result":"근거와 한계를 명확하게 표시했습니다."],"diff":"- 이전 문장\n+ 보완 문장"]
        display(WFComparisonView(state:sample,value:comparison),width:900,height:650)
        try await capture("22-comparison")
        NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
        testWindow.setFrame(NSRect(x:50,y:50,width:760,height:540),display:true)
        try await capture("22b-comparison-narrow-dark")
        NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        display(WFScienceView(state:sample,jobID:first),width:800,height:720)
        try await capture("23-science")
        NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
        testWindow.setFrame(NSRect(x:50,y:50,width:700,height:540),display:true)
        try await capture("23b-science-narrow-dark")
        NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        _ = try await sample.mutate("/api/jobs/\(waiting.id)/stop", refreshAfter:false)
        for tab in ["general","maintenance","storage"] {
            display(NativeSettingsView(state:sample,tab:tab),width:760,height:650)
            try await capture("24-settings-"+tab)
            if tab == "maintenance" {
                try await press("내용 확인·복구")
                if let sheet=testWindow.attachedSheet {
                    try await capture("24b-backup-confirmation",target:sheet)
                    if let cancel=nativeAXElements(sheet.contentView as Any).first(where:{nativeAXText($0,"accessibilityLabel")=="취소" || nativeAXText($0,"accessibilityTitle")=="취소"}) {_=nativeAXPress(cancel)}
                }
            }
            if tab == "storage" {
                let nodes=nativeAXElements(testWindow.contentView as Any)
                try JSONSerialization.data(withJSONObject:nodes.map{["type":String(describing:type(of:$0)),"role":nativeAXText($0,"accessibilityRole") ?? "","label":nativeAXText($0,"accessibilityLabel") ?? "","title":nativeAXText($0,"accessibilityTitle") ?? "","id":nativeAXText($0,"accessibilityIdentifier") ?? ""]},options:.prettyPrinted).write(to:folder.appendingPathComponent("storage-accessibility.json"))
                var selectedCandidate=false
                for node in nodes where ((nativeAXText(node,"accessibilityLabel") ?? "") + (nativeAXText(node,"accessibilityTitle") ?? "")).contains("오류 출력 로그") || ["AXCheckBox","AXSwitch"].contains(nativeAXText(node,"accessibilityRole") ?? "") {
                    if let toggle=node as? NSSwitch {
                        toggle.performClick(nil)
                        selectedCandidate=true; break
                    }
                    if nativeAXPress(node) { selectedCandidate=true; break }
                }
                guard selectedCandidate else {throw NSError(domain:"VisualCheck",code:5)}
                try await Task.sleep(for:.milliseconds(350))
                try await press("선택 항목 미리보기")
                try await capture("24c-cleanup-preview")
                try await press("선택 항목을 휴지통으로 이동")
                guard let sheet=testWindow.attachedSheet else {throw NSError(domain:"VisualCheck",code:6)}
                try await capture("24d-cleanup-confirmation",target:sheet)
                if let cancel=nativeAXElements(sheet.contentView as Any).first(where:{nativeAXText($0,"accessibilityLabel")=="취소" || nativeAXText($0,"accessibilityTitle")=="취소"}) {_=nativeAXPress(cancel)}
                try nativeRequire(FileManager.default.fileExists(atPath:root.appendingPathComponent(".local/runs/"+first+"/work-fixture.stderr.log").path))
            }
            NSApp.appearance=NSAppearance(named:.darkAqua)
        testWindow.appearance=NSAppearance(named:.darkAqua)
            testWindow.setFrame(NSRect(x:50,y:50,width:620,height:540),display:true)
            try await capture("25-settings-narrow-dark-"+tab)
            NSApp.appearance=NSAppearance(named:.aqua)
        testWindow.appearance=NSAppearance(named:.aqua)
        }
        NSApp.appearance=NSAppearance(named:.accessibilityHighContrastAqua)
        testWindow.appearance=NSAppearance(named:.accessibilityHighContrastAqua)
        display(NativeJobDetailView(state:sample, showDocument:.constant(false)).environment(\.nativeMotionPaused,true))
        sample.detail["job"]["status"]="running"
        sample.detail["events"] = .array(sample.events + [["id":9010,"kind":"execution","actor":"claude","at":1]])
        try await capture("26-reduce-motion-increased-contrast")
        try await Task.sleep(for:.seconds(1.8))
        try await capture("26b-reduce-motion-static-next")
        testWindow=workspaceWindow
        testWindow.makeKeyAndOrderFront(nil)
        testWindow.zoom(nil)
        try await capture("27-expanded-window")
        testWindow.collectionBehavior.insert(.fullScreenPrimary)
        testWindow.toggleFullScreen(nil)
        try await Task.sleep(for:.seconds(2))
        try await capture("28-full-screen")
        testWindow.toggleFullScreen(nil)
        try await Task.sleep(for:.seconds(2))
        if let key=NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:.command,timestamp:0,windowNumber:testWindow.windowNumber,context:nil,characters:"n",charactersIgnoringModifiers:"n",isARepeat:false,keyCode:45) {
            try nativeRequire(NSApp.mainMenu?.performKeyEquivalent(with:key) == true,"Command-N must have a native menu action")
            try await Task.sleep(for:.milliseconds(350))
            try nativeRequire(sample.showComposer,"Command-N must open the new-job sheet")
            if let sheet=testWindow.attachedSheet { try await capture("29-keyboard-new-job",target:sheet) }
            sample.showComposer=false
            try await Task.sleep(for:.milliseconds(200))
            print("Native Command-N opens the new-job composer")
        }
        let ax=nativeAXElements(testWindow.contentView as Any)
        let labels=ax.compactMap{nativeAXText($0,"accessibilityLabel") ?? nativeAXText($0,"accessibilityTitle")}.filter{!$0.isEmpty}
        try JSONSerialization.data(withJSONObject:labels,options:[.prettyPrinted,.sortedKeys]).write(to:folder.appendingPathComponent("accessibility-labels.json"))
        try nativeRequire(!labels.isEmpty,"Native accessibility tree is empty")
        let editor=NSTextView(frame:NSRect(x:0,y:0,width:300,height:100))
        testWindow.contentView=editor;testWindow.makeFirstResponder(editor)
        editor.setMarkedText("한",selectedRange:NSRange(location:1,length:0),replacementRange:NSRange(location:NSNotFound,length:0))
        try nativeRequire(!nativeCanSubmit(),"IME marked text must block submission")
        editor.unmarkText();try nativeRequire(nativeCanSubmit())
        try JSONSerialization.data(withJSONObject:captures,options:[.prettyPrinted,.sortedKeys]).write(to:folder.appendingPathComponent("manifest.json"))
        print("Compositor screen matrix, native accessibility tree and actual IME marked-text guard passed. Captures: \(captures.count)")
        print("VoiceOver spoken reading, physical printer delivery and older macOS runtime not tested")
    }
}

@MainActor
func nativeAXText(_ node:NSObject,_ name:String)->String? {
    let selector=NSSelectorFromString(name)
    guard node.responds(to:selector) else{return nil}
    let value=node.perform(selector)?.takeUnretainedValue()
    return value as? String ?? (value as? NSAttributedString)?.string
}
@MainActor
func nativeAXPress(_ node:NSObject)->Bool {
    let selector=NSSelectorFromString("accessibilityPerformPress")
    guard node.responds(to:selector),let method=node.method(for:selector) else{return false}
    typealias Action = @convention(c) (AnyObject,Selector)->Bool
    return unsafeBitCast(method,to:Action.self)(node,selector)
}
@MainActor
func nativeAXElements(_ root:Any,depth:Int=0) -> [NSObject] {
    guard depth<35,let node=root as? NSObject else{return []}
    let selector=NSSelectorFromString("accessibilityChildren")
    let children=node.responds(to:selector) ? node.perform(selector)?.takeUnretainedValue() as? [Any] ?? [] : []
    return [node] + children.flatMap{nativeAXElements($0,depth:depth+1)}
}

@MainActor
func nativeScrollViews(_ view:NSView?) -> [NSScrollView] {
    guard let view else{return []}
    return (view as? NSScrollView).map{[$0]} ?? view.subviews.flatMap{nativeScrollViews($0)}
}

@MainActor
func nativeAXFrame(_ node:NSObject)->CGRect? {
    let selector=NSSelectorFromString("accessibilityFrame")
    guard node.responds(to:selector),let method=node.method(for:selector) else{return nil}
    typealias Frame=@convention(c) (AnyObject,Selector)->CGRect
    return unsafeBitCast(method,to:Frame.self)(node,selector)
}

@MainActor
func nativeWheel(_ scroll:NSScrollView,delta:Int32) {
    if let cg=CGEvent(scrollWheelEvent2Source:nil,units:.pixel,wheelCount:1,wheel1:delta,wheel2:0,wheel3:0),let event=NSEvent(cgEvent:cg) {scroll.scrollWheel(with:event)}
}
#endif
