import SwiftUI
import AppKit
import UserNotifications
import WebKit
import Quartz
import UniformTypeIdentifiers

private final class BinaryRedirectGuard:NSObject,URLSessionTaskDelegate,@unchecked Sendable {
    func urlSession(_ session:URLSession,task:URLSessionTask,willPerformHTTPRedirection response:HTTPURLResponse,newRequest request:URLRequest,completionHandler:@escaping @Sendable (URLRequest?)->Void) {completionHandler(nil)}
}
struct Status: Decodable {
    struct Event: Decodable { let id: Int; let at: Double; let kind: String; let status: String }
    let active: Int; let waiting: Int; let questions: Int
    let notifications: [Event]; let notification_enabled: Bool; let can_shutdown: Bool?
}
@MainActor
final class Workbench: NSObject, NSWindowDelegate, NSApplicationDelegate, UNUserNotificationCenterDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
    static weak var shared: Workbench?
    override init() { super.init(); Self.shared = self }
    let root = URL(fileURLWithPath: (CommandLine.arguments.contains("--window-check") ? ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE_ROOT"] : nil) ?? Bundle.main.object(forInfoDictionaryKey: "ClaudexRoot") as? String ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Code/claudex-workbench").path)
    var item: NSStatusItem!; var timer: Timer?; var lastEvent = 0
    var initialized = false; var enabled = false; var fetching = false
    var statusLine: NSMenuItem!; var toggle: NSMenuItem!; var stop: NSMenuItem!
    var previewWindow: NSWindow?; var previewView: QLPreviewView?; var previewDirectory: URL?
    var testDownloadURL: URL?; var testReportURL: URL?
    var reportPreparing = false; var reportView: WKWebView?; var reportDestination: URL?; var reportMode = ""; var terminationPending = false
    var window: NSWindow?; weak var webView: WKWebView?; var documentReady=false; var loading = false
    lazy var binarySession=URLSession(configuration:.ephemeral,delegate:BinaryRedirectGuard(),delegateQueue:nil)
    var fixtureURL: URL? {
        guard CommandLine.arguments.contains("--window-check"), let raw = ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE_URL"], let url = URL(string:raw), url.scheme == "http", url.host == "127.0.0.1", url.port != nil else { return nil }
        return url
    }
    var baseURL: URL { fixtureURL ?? URL(string:"http://127.0.0.1:8769")! }
    lazy var state = WorkbenchState(root:root, fixtureBaseURL:fixtureURL)
    let launched = Date().timeIntervalSince1970
    func applicationDidFinishLaunching(_ notification: Notification) {
        Self.shared = self
        NSApp.setActivationPolicy(.regular)
        state.onPickFiles = { [weak self] directory,done in self?.pickFiles(directory:directory,done:done) }
        state.onPreview = { [weak self] endpoint,name in self?.preview(endpoint,name:name) }
        state.onPreviewFile = { [weak self] path in self?.previewLocalFile(path) }
        state.onDownload = { [weak self] endpoint,name in self?.downloadEndpoint(endpoint,name:name) }
        state.onPrint = { [weak self] mode in self?.printReport(mode:mode) }
        state.onNotifications = { [weak self] enabled in if enabled { self?.enableNotifications() } else { self?.setNotifications(false) } }
        state.onReconnect = { [weak self] in self?.openWorkspace() }
        state.onQuotaRecoveryNotifications = { [weak self] enabled in self?.setQuotaRecoveryNotifications(enabled) }
        state.onQuotaRecovered = { [weak self] windows in self?.notifyQuotaRecovery(windows) }
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let url = Bundle.main.url(forResource: "workbench-brand", withExtension: "svg"),
           let mark = NSImage(contentsOf: url) {
            mark.size = NSSize(width: 18, height: 18 * mark.size.height / mark.size.width)
            mark.isTemplate = true
            mark.accessibilityDescription = "Claudex Workbench"
            item.button?.image = mark
        }
        item.button?.imageScaling = .scaleProportionallyDown
        item.isVisible = UserDefaults.standard.object(forKey:"showMenuBarExtra") as? Bool ?? true
        item.button?.toolTip = "Claudex Workbench"
        let menu = NSMenu()
        statusLine = NSMenuItem(title: "서버 연결 확인 중…", action: nil, keyEquivalent: ""); menu.addItem(statusLine)
        add(menu, "작업실 열기", #selector(openWorkspace))
        toggle = add(menu, "macOS 알림 켜기", #selector(toggleNotifications))
        stop = add(menu, "서버 안전하게 종료", #selector(stopServer))
        menu.addItem(.separator()); add(menu, "앱 종료", #selector(quit))
        item.menu = menu
        UNUserNotificationCenter.current().delegate = self
        openWorkspace()
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in Task { @MainActor in self?.refresh() } }
        refresh()
#if CLAUDEX_CHECKS
        if CommandLine.arguments.contains("--window-check") {
            Task {await runWindowCheck()}
        }
#endif
    }
    func applicationDockMenu(_ sender:NSApplication) -> NSMenu? {
        let menu = NSMenu(); menu.autoenablesItems = false
        add(menu, "작업실 열기", #selector(openWorkspace))
        add(menu, "새 작업…", #selector(newJob)).isEnabled = state.connected && !state.showComposer
        add(menu, "작업 검색", #selector(searchJobs))
        return menu
    }
    func presentSavePanel(_ panel:NSSavePanel, completion:@escaping (NSApplication.ModalResponse)->Void) {
        panel.canCreateDirectories = true
        panel.canSelectHiddenExtension = true
        if let window { panel.beginSheetModal(for:window,completionHandler:completion) }
        else { panel.begin(completionHandler:completion) }
    }
    func exportSelected(_ format:String) {
        guard let id=state.selectedID else { return }
        downloadEndpoint("/api/jobs/"+id+"/export?format="+format,name:"claudex-"+String(id.prefix(8))+"."+format)
    }
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool {guard window != nil else{return true};showWorkspace();return false}
    func applicationDidBecomeActive(_ notification:Notification) {if let window,!window.isVisible {showWorkspace()}}
    @discardableResult func add(_ menu: NSMenu, _ title: String, _ action: Selector) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: action, keyEquivalent: ""); entry.target = self; menu.addItem(entry); return entry
    }
    func request(_ path: String, body: [String: Any]? = nil, done: @escaping @MainActor (Data?, Error?) -> Void) {
        guard let token = try? String(contentsOf: root.appendingPathComponent(".local/native-token"), encoding: .utf8),
              path.hasPrefix("/api/"), !path.hasPrefix("//"), let url = URL(string: path, relativeTo:baseURL)?.absoluteURL,
              url.scheme == baseURL.scheme, url.host == baseURL.host, url.port == baseURL.port else { done(nil,NSError(domain:"Workbench",code:1,userInfo:[NSLocalizedDescriptionKey:"잘못된 서버 요청입니다."])); return }
        var request = URLRequest(url:url);request.timeoutInterval = 60
        request.setValue("Bearer "+token.trimmingCharacters(in:.whitespacesAndNewlines),forHTTPHeaderField:"Authorization")
        if let body {request.httpMethod="POST";request.setValue("application/json",forHTTPHeaderField:"Content-Type");request.setValue(baseURL.absoluteString.trimmingCharacters(in:CharacterSet(charactersIn:"/")),forHTTPHeaderField:"Origin");request.httpBody=try? JSONSerialization.data(withJSONObject:body)}
        Task {
            do {let (data,response)=try await binarySession.data(for:request)
                guard let http=response as? HTTPURLResponse else {throw URLError(.badServerResponse)}
                if http.statusCode < 200 || http.statusCode >= 300 {let message=(try? JSONSerialization.jsonObject(with:data) as? [String:Any])?["error"] as? String ?? "서버 요청을 처리하지 못했습니다.";throw NSError(domain:"Workbench",code:http.statusCode,userInfo:[NSLocalizedDescriptionKey:message])}
                done(data,nil)
            }catch{done(nil,error)}
        }
    }
    @objc func openWorkspace() {
        showWorkspace()
        guard !loading else {return};loading=true
        if fixtureURL != nil {loading=false;refresh();return}
        let path=root.appendingPathComponent("start.sh").path
        Task {
            do {try await Self.startServer(path:path);loading=false;webView?.reload();refresh();await state.refresh()}
            catch {loading=false;state.recordConnectionFailure(error.localizedDescription)}
        }
    }
    nonisolated static func startServer(path:String) async throws {
        try await withCheckedThrowingContinuation { (continuation:CheckedContinuation<Void,Error>) in
            DispatchQueue.global(qos:.utility).async {
                let process=Process();process.executableURL=URL(fileURLWithPath:"/bin/bash");process.arguments=[path,"8769","--no-open"]
                var env=ProcessInfo.processInfo.environment;env["PATH"]="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin";process.environment=env
                let pipe=Pipe();process.standardOutput=pipe;process.standardError=pipe;process.standardInput=FileHandle.nullDevice
                do {try process.run();let output=pipe.fileHandleForReading.readDataToEndOfFile();process.waitUntilExit()
                    if process.terminationStatus==0 {continuation.resume()}else{continuation.resume(throwing:NSError(domain:"Workbench",code:Int(process.terminationStatus),userInfo:[NSLocalizedDescriptionKey:String(data:output,encoding:.utf8) ?? "서버 실행 실패"]))}
                }catch{continuation.resume(throwing:error)}
            }
        }
    }
    func showWorkspace() {window?.deminiaturize(nil);window?.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)}
    func windowShouldClose(_ sender:NSWindow)->Bool {sender.orderOut(nil);return false}
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {false}
    func registerWindow(_ window:NSWindow) {Self.shared=self;self.window=window;window.delegate=self;window.toolbarStyle = .unifiedCompact;window.setFrameAutosaveName("ClaudexNativeWorkspace");window.minSize=NSSize(width:760,height:540);window.collectionBehavior.insert(.fullScreenPrimary)}
    func userContentController(_ userContentController:WKUserContentController,didReceive message:WKScriptMessage) {}
    func pickFiles(directory:Bool,done:@escaping ([String])->Void) {
        let panel=filePanel(directory ? "project":"required-files")
        guard let window else {return};panel.beginSheetModal(for:window){result in if result == .OK {done(panel.urls.prefix(100).map(\.path))}}
    }
    func preview(_ endpoint:String,name:String) {
        guard validPreviewEndpoint(endpoint),["pdf","pptx","docx","xlsx","pages","numbers","key","rtf","odt","hwp","hwpx","txt","md","csv","json","png","jpg","jpeg","gif","webp"].contains((name as NSString).pathExtension.lowercased()) else {alert("잘못된 미리보기 요청입니다.");return}
        request(endpoint){data,error in guard let data,error==nil,data.count<=50*1024*1024 else {self.alert(error?.localizedDescription ?? "문서가 없거나 50 MB를 넘습니다.");return};self.showPreview(data,name:name)}
    }
    func downloadEndpoint(_ endpoint:String,name:String) {
        let exportPath=URL(string:endpoint)?.path ?? ""
        guard validPreviewEndpoint(endpoint) || exportPath.range(of:"^/api/jobs/[a-f0-9]{32}/export$",options:.regularExpression) != nil else {alert("잘못된 다운로드 요청입니다.");return}
        request(endpoint){data,error in
            guard let data,error==nil,data.count<=50*1024*1024 else {self.alert(error?.localizedDescription ?? "다운로드 용량 제한을 초과했습니다.");return}
            if CommandLine.arguments.contains("--window-check") {let url=FileManager.default.temporaryDirectory.appendingPathComponent("claudex-native-download-"+UUID().uuidString);do{try data.write(to:url);self.testDownloadURL=url}catch{self.alert(error.localizedDescription)};return}
            let panel=NSSavePanel();panel.nameFieldStringValue=(name as NSString).lastPathComponent
            self.presentSavePanel(panel){result in guard result == .OK,let url=panel.url else{return};do{try data.write(to:url,options:.atomic)}catch{self.alert(error.localizedDescription)}}
        }
    }
    func printReport(mode:String) {
        guard ["pdf","print"].contains(mode),let id=state.selectedID,id.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil else{return}
        request("/api/jobs/"+id+"/export?format=md"){data,error in
            guard let data,error==nil,let text=String(data:data,encoding:.utf8),text.utf8.count<=10*1024*1024 else {self.alert(error?.localizedDescription ?? "보고서를 읽지 못했습니다.");return}
            guard self.documentReady,let webView=self.webView else {self.alert("문서가 준비된 후 다시 시도하세요.");return}
            let args=[text,mode,"claudex-"+String(id.prefix(8))+".pdf"]
            guard let encoded=try? JSONEncoder().encode(args),let literal=String(data:encoded,encoding:.utf8) else{return}
            webView.evaluateJavaScript("window.nativePrintDocument(..."+literal+")"){ _,error in if let error {self.state.error="보고서 준비 실패: "+error.localizedDescription}}
        }
    }
    @objc func newJob() { showWorkspace(); shortcut("new") }
    @objc func searchJobs() { showWorkspace(); shortcut("search") }
    @objc func submitRequest() { shortcut("submit") }
    @objc func printSelected() { shortcut("print") }
    func shortcut(_ name:String) {
        switch name {case "new":state.showComposer=true;case "search":state.searchFocusRequest += 1;case "submit":if let editor=window?.firstResponder as? NSTextView,editor.hasMarkedText(){return};NotificationCenter.default.post(name:Notification.Name("ClaudexSubmitRequest"),object:nil);case "print":printReport(mode:"print");default:break}
    }
    func prepareReport(_ html:String,mode:String,name:String) {
        guard !reportPreparing && reportView == nil else { alert("다른 보고서의 인쇄·저장이 진행 중입니다."); return }; reportPreparing = true
        if mode == "pdf" && !CommandLine.arguments.contains("--window-check") {
            let panel = NSSavePanel(); panel.allowedContentTypes = [.pdf]; panel.nameFieldStringValue = (name as NSString).lastPathComponent
            presentSavePanel(panel) { response in if response == .OK, let url = panel.url { self.loadReport(html,mode:mode,destination:url) } else { self.reportPreparing = false } }
        } else {
            let url = mode == "pdf" ? FileManager.default.temporaryDirectory.appendingPathComponent("claudex-report-"+UUID().uuidString+".pdf") : nil
            loadReport(html,mode:mode,destination:url)
        }
    }
    func loadReport(_ html:String,mode:String,destination:URL?) {
        reportPreparing = false
        let config = WKWebViewConfiguration(); config.websiteDataStore = .nonPersistent(); config.defaultWebpagePreferences.allowsContentJavaScript = false
        let view = WKWebView(frame:NSRect(x:0,y:0,width:505,height:751),configuration:config); view.navigationDelegate = self
        reportView = view; reportDestination = destination; reportMode = mode
        view.loadHTMLString(html,baseURL:baseURL)
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!) {
        guard webView === reportView else { return }
        let info = NSPrintInfo.shared.copy() as! NSPrintInfo
        info.paperSize = NSSize(width:595.28,height:841.89); info.leftMargin = 45; info.rightMargin = 45; info.topMargin = 45; info.bottomMargin = 45
        info.horizontalPagination = .fit; info.verticalPagination = .automatic; info.isHorizontallyCentered = false; info.isVerticallyCentered = false
        if let url = reportDestination { info.jobDisposition = .save; info.dictionary()[NSPrintInfo.AttributeKey.jobSavingURL] = url }
        let operation = webView.printOperation(with:info); operation.showsPrintPanel = reportMode == "print"; operation.showsProgressPanel = reportMode == "print"
        guard let window = window else { reportView = nil; reportDestination = nil; return }
        // WebKit computes print pages asynchronously; synchronous run() stalls its IPC callbacks.
        operation.runModal(for:window,delegate:self,didRun:#selector(reportPrinted(_:success:context:)),contextInfo:nil)
    }
    @objc nonisolated func reportPrinted(_ operation:NSPrintOperation,success:Bool,context:UnsafeMutableRawPointer?) {
        Task { @MainActor in reportCompleted(success:success) }
    }
    func reportCompleted(success:Bool) {
        if reportMode == "pdf" {
            if success, let url = reportDestination, (try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 0) ?? 0 > 0 {
                if CommandLine.arguments.contains("--window-check") { testReportURL = url }
                else { state.error = "PDF를 저장했습니다: "+url.path }
            } else { alert("PDF 저장에 실패했습니다. 저장 위치와 권한을 확인하세요.") }
        }
        reportView = nil; reportDestination = nil; reportMode = ""
    }
    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error) {
        if webView === reportView { reportView = nil; reportDestination = nil; alert("보고서를 열지 못했습니다: "+error.localizedDescription) }
    }
    func filePanel(_ target:String) -> NSOpenPanel {
        let panel = NSOpenPanel(); panel.canChooseDirectories = target == "project"; panel.canChooseFiles = target != "project"; panel.allowsMultipleSelection = target != "project"
        panel.prompt = "선택"; panel.message = target == "project" ? "프로젝트·자료 폴더를 선택하세요." : "필수 자료 파일을 선택하세요."
        return panel
    }
    func validPreviewEndpoint(_ value:String) -> Bool {
        guard value.utf8.count <= 18000, let url = URL(string:value), url.scheme == nil, url.host == nil, url.fragment == nil else { return false }
        return url.path.range(of:"^/api/artifacts/[a-f0-9]{32}/[^/]+$",options:.regularExpression) != nil || url.path.range(of:"^/api/jobs/[a-f0-9]{32}/source$",options:.regularExpression) != nil
    }
    func showPreview(_ data:Data,name:String) {
        do {
            previewView?.previewItem = nil
            if let previous = previewDirectory { try? FileManager.default.removeItem(at:previous) }
            let directory = FileManager.default.temporaryDirectory.appendingPathComponent("claudex-preview-"+UUID().uuidString,isDirectory:true)
            try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700]); previewDirectory = directory
            let file = directory.appendingPathComponent((name as NSString).lastPathComponent); try data.write(to:file,options:.atomic)
            showPreviewFile(file)
        } catch { alert(error.localizedDescription) }
    }
    func previewLocalFile(_ path: String) {
        guard path.hasPrefix("/"), !path.contains("\0") else { alert("파일의 절대 경로를 확인하세요."); return }
        let file = URL(fileURLWithPath: path)
        guard (try? file.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else { alert("미리볼 파일이 없거나 접근할 수 없습니다."); return }
        previewView?.previewItem = nil
        if let previous = previewDirectory { try? FileManager.default.removeItem(at: previous); previewDirectory = nil }
        showPreviewFile(file)
    }
    private func showPreviewFile(_ file: URL) {
            if previewWindow == nil {
                let panel = NSWindow(contentRect:NSRect(x:0,y:0,width:900,height:700),styleMask:[.titled,.closable,.resizable,.miniaturizable],backing:.buffered,defer:false)
                panel.collectionBehavior.insert(.fullScreenAuxiliary)
                panel.isReleasedWhenClosed = false; panel.minSize = NSSize(width:420,height:400); panel.center()
                let view = QLPreviewView(frame:panel.contentView!.bounds,style:.normal)!; view.autoresizingMask = [.width,.height]; panel.contentView = view; previewWindow = panel; previewView = view
            }
            previewWindow?.title = file.lastPathComponent; previewView?.previewItem = file as NSURL; previewView?.refreshPreviewItem(); previewWindow?.makeKeyAndOrderFront(nil)
    }
    func applicationWillTerminate(_ notification:Notification) { previewView?.previewItem = nil; if let directory = previewDirectory { try? FileManager.default.removeItem(at:directory) } }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        let local = url.scheme == baseURL.scheme && url.host == baseURL.host && url.port == baseURL.port
        if webView === reportView {
            decisionHandler(navigationAction.navigationType == .other && (local || url.scheme == "about") ? .allow : .cancel); return
        }
        if navigationAction.shouldPerformDownload { decisionHandler(local || url.scheme == "blob" ? .download : .cancel); return }
        if local || url.scheme == "about" || url.scheme == "blob" { decisionHandler(.allow); return }
        if navigationAction.navigationType == .linkActivated && ["http","https"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, ["http","https"].contains(url.scheme ?? "") {
            if url.host == baseURL.host && url.port == baseURL.port { webView.load(navigationAction.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor @Sendable (Bool) -> Void) {
        let alert = NSAlert(); alert.messageText = "Claudex Workbench"; alert.informativeText = message; alert.addButton(withTitle: "확인"); alert.addButton(withTitle: "취소"); completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping @MainActor @Sendable (URL?) -> Void) {
        if CommandLine.arguments.contains("--window-check") {
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("claudex-download-" + UUID().uuidString + ".txt")
            testDownloadURL = url; completionHandler(url); return
        }
        let panel = NSSavePanel(); panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        presentSavePanel(panel) { result in completionHandler(result == .OK ? panel.url : nil) }
    }
    func refresh() {
        DispatchQueue.main.async {
            if self.fetching { return }; self.fetching = true
            self.request("/api/native/status") { data, _ in
                DispatchQueue.main.async {
                    self.fetching = false
                    guard let data = data, let status = try? JSONDecoder().decode(Status.self, from: data) else { self.statusLine.title = "서버 꺼짐 · 작업실 열기로 시작"; self.stop.isEnabled = false; return }
                    self.statusLine.title = "작업 \(status.active)개 · 답변 대기 \(status.questions)개"
                    self.item.button?.title = status.questions > 0 ? " \(status.questions)" : ""
                    self.stop.isEnabled = status.can_shutdown ?? (status.active == 0)
                    self.enabled = status.notification_enabled; self.toggle.title = self.enabled ? "macOS 알림 끄기" : "macOS 알림 켜기"
                    let newest = status.notifications.last?.id ?? 0
                    if !self.initialized || newest < self.lastEvent { self.lastEvent = newest; self.initialized = true; return }
                    for event in status.notifications where event.id > self.lastEvent && event.at >= self.launched {
                        if self.enabled { self.notify(event) }
                    }
                    self.lastEvent = max(self.lastEvent, newest)
                }
            }
        }
    }
    @objc func toggleNotifications() {
        if enabled { setNotifications(false); return }
        enableNotifications()
    }
    func enableNotifications() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { allowed, error in
            Task { @MainActor in if allowed { self.setNotifications(true) } else { self.alert(error?.localizedDescription ?? "알림 권한이 허용되지 않았습니다. macOS 시스템 설정의 알림에서 변경할 수 있습니다.") } }
        }
    }
    func setNotifications(_ enabled: Bool) {
        request("/api/native/notifications", body: ["enabled": enabled]) { _, error in if let error = error { self.alert(error.localizedDescription) }; self.refresh();Task {await self.state.refresh()} }
    }
    func setQuotaRecoveryNotifications(_ enabled: Bool) {
        guard enabled else { state.setQuotaRecoveryNotifications(false); return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { allowed, error in
            Task { @MainActor in
                if allowed { self.state.setQuotaRecoveryNotifications(true) }
                else { self.alert(error?.localizedDescription ?? "알림 권한이 허용되지 않았습니다. macOS 시스템 설정의 알림에서 변경할 수 있습니다.") }
            }
        }
    }
    func notifyQuotaRecovery(_ windows: [String]) {
        let content = UNMutableNotificationContent()
        content.title = "Claudex · 사용 한도가 회복됐습니다"
        content.body = windows.joined(separator: "\n")
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "claudex-quota-" + UUID().uuidString, content: content, trigger: nil)) { error in
            if let error { NSLog("Quota notification: %@", error.localizedDescription) }
        }
    }
    func notify(_ event: Status.Event) {
        let content = UNMutableNotificationContent()
        content.title = event.kind == "question" ? "Claudex · 답변이 필요합니다" : "Claudex · 작업 상태 변경"
        content.body = "작업실에서 결과와 필요한 조치를 확인하세요."; content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "claudex-\(event.id)", content: content, trigger: nil)) { error in if let error = error { NSLog("Notification: %@", error.localizedDescription) } }
    }
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) { Task { @MainActor in Workbench.shared?.openWorkspace() }; completionHandler() }
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification, withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) { completionHandler([.banner,.sound]) }
    @objc func stopServer() { request("/api/native/shutdown", body: [:]) { _, error in if let error = error { self.alert(error.localizedDescription) }; self.refresh() } }
    @objc func quit() { NSApplication.shared.terminate(nil) }
    func quitAlert(canStop:Bool,connected:Bool) -> NSAlert {
        let panel = NSAlert(); panel.messageText = "작업실을 어떻게 종료할까요?"
        panel.informativeText = connected ? (canStop ? "앱과 서버를 함께 종료할 수 있습니다. 앱만 종료하면 서버는 계속 실행되며 macOS 알림은 멈춥니다." : "진행·대기 작업 또는 정리 중인 작업자가 있습니다. 앱만 종료하면 서버와 작업은 계속되며 macOS 알림은 멈춥니다.") : "서버 상태를 확인하지 못했습니다. 앱만 종료하며 서버와 작업을 강제로 중단하지 않습니다."
        if canStop && connected { panel.addButton(withTitle:"앱과 서버 종료") }
        panel.addButton(withTitle:"앱만 종료"); panel.addButton(withTitle:"취소"); panel.buttons.last?.keyEquivalent = "\u{1b}"
        return panel
    }
    func applicationShouldTerminate(_ sender:NSApplication) -> NSApplication.TerminateReply {
        if CommandLine.arguments.contains("--window-check") { return .terminateNow }
        if reportPreparing || reportView != nil { alert("인쇄·PDF 저장을 마치거나 취소한 뒤 종료하세요."); return .terminateCancel }
        if terminationPending { return .terminateCancel }; terminationPending = true
        request("/api/native/status") { data,_ in
            DispatchQueue.main.async {
                let status = data.flatMap { try? JSONDecoder().decode(Status.self,from:$0) }
                let canStop = status?.can_shutdown ?? (status?.active == 0)
                let choice = self.quitAlert(canStop:canStop,connected:status != nil).runModal()
                if choice == .alertFirstButtonReturn && canStop && status != nil {
                    self.request("/api/native/shutdown",body:[:]) { _,error in DispatchQueue.main.async {
                        self.terminationPending = false
                        if let error = error { self.alert(error.localizedDescription); sender.reply(toApplicationShouldTerminate:false) }
                        else { sender.reply(toApplicationShouldTerminate:true) }
                    } }
                } else {
                    self.terminationPending = false
                    sender.reply(toApplicationShouldTerminate:choice == (canStop && status != nil ? .alertSecondButtonReturn : .alertFirstButtonReturn))
                }
            }
        }
        return .terminateLater
    }
    func captureFixtureView(_ view:NSView?,name:String) {
        guard fixtureURL != nil,let view,let rep=view.bitmapImageRepForCachingDisplay(in:view.bounds) else{return}
        view.cacheDisplay(in:view.bounds,to:rep)
        if let data=rep.representation(using:.png,properties:[:]) {try? data.write(to:root.appendingPathComponent(".local/"+name))}
    }
#if CLAUDEX_CHECKS
    func runWindowCheck() async {
        do {
            guard fixtureURL != nil,ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE"]=="1" else {throw NSError(domain:"NativeCheck",code:1,userInfo:[NSLocalizedDescriptionKey:"Window check requires an isolated fixture"])}
            if ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] == "check-failure" {
                try nativeRequire(false, "Synthetic UI check failure: expected clean exit")
            }
            for _ in 0..<150 {if window != nil,webView != nil,!state.jobs.isEmpty {break};try await Task.sleep(for:.milliseconds(200))}
            guard let window,let web=webView,!state.jobs.isEmpty else {throw NSError(domain:"NativeCheck",code:10,userInfo:[NSLocalizedDescriptionKey:"Initial readiness window=\(window != nil) web=\(webView != nil) jobs=\(state.jobs.count) error=\(state.error ?? "none") windows=\(NSApp.windows.map{[$0.title,String($0.isVisible),String(describing:type(of:$0.contentView))]})"])}
            try nativeRequire(window.contentView != nil && !(window.contentView is WKWebView))
            try nativeRequire(web.url?.path=="/native-document.html")
            if ["ui-polish", "quota-table", "performance", "scroll-profile", "sidebar-ux", "pins-donuts", "document-motion"].contains(ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_FOCUS"] ?? "") {
                try await runVisualChecks()
                NSApp.terminate(nil)
                return
            }
            let id=ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE_JOB"] ?? state.jobs[0].id
            await state.selectJob(id)
            state.showDocument(["kind":"markdown","job":.string(id),"text":"# Native fixture\n\n$E=mc^2$\n\n**safe** <script>bad()</script>\n\n[source](project/source.txt:2)"])
            try await Task.sleep(for:.seconds(2))
            let result=try await web.evaluateJavaScript("JSON.stringify({text:document.body.innerText,math:document.querySelectorAll('math').length,scripts:document.querySelector('#native-document').querySelectorAll('script').length,errors:window.__nativeErrors,operational:typeof window.boot})") as? String ?? ""
            guard result.contains("Native fixture"),result.contains("\"scripts\":0"),result.contains("\"math\":1"),result.contains("\"errors\":[]") else {throw NSError(domain:"NativeCheck",code:2,userInfo:[NSLocalizedDescriptionKey:result])}
            let panel=filePanel("required-files");try nativeRequire(panel.canChooseFiles && panel.allowsMultipleSelection && !panel.canChooseDirectories)
            try nativeRequire(filePanel("project").canChooseDirectories)
            let sample=Data("Native Quick Look fixture".utf8);showPreview(sample,name:"fixture.txt");try nativeRequire(previewView?.previewItem != nil);previewWindow?.orderOut(nil)
            downloadEndpoint("/api/artifacts/"+id+"/fixture.txt",name:"fixture.txt")
            for _ in 0..<50 {if testDownloadURL != nil {break};try await Task.sleep(for:.milliseconds(200))}
            guard let download=testDownloadURL,try String(contentsOf:download,encoding:.utf8).contains("synthetic marker") else{throw URLError(.cannotDecodeContentData)}
            var report="# Pagination fixture\n\n"
            for i in 0..<220 {report += "Paragraph \(i): This is a synthetic pagination test with enough text to span multiple A4 pages.\n\n"}
            report += "FINALPRINTMARKER"
            let args=String(data:try JSONEncoder().encode([report,"pdf","fixture.pdf"]),encoding:.utf8)!
            _=try await web.evaluateJavaScript("window.nativePrintDocument(..."+args+")")
            for _ in 0..<150 {if testReportURL != nil {break};try await Task.sleep(for:.milliseconds(200))}
            guard let file=testReportURL,let pdf=PDFDocument(url:file),pdf.pageCount>1,pdf.string?.contains("FINALPRINTMARKER")==true else{throw NSError(domain:"NativeCheck",code:3,userInfo:[NSLocalizedDescriptionKey:"Paginated PDF verification failed"])}
            captureFixtureView(window.contentView,name:"native-window.png")
            window.setContentSize(NSSize(width:760,height:650));try await Task.sleep(for:.milliseconds(500));captureFixtureView(window.contentView,name:"native-narrow.png")
            window.appearance=NSAppearance(named:.darkAqua);try await Task.sleep(for:.milliseconds(300));captureFixtureView(window.contentView,name:"native-dark.png")
            window.appearance=nil;window.setContentSize(NSSize(width:1250,height:850));state.showComposer=true;try await Task.sleep(for:.milliseconds(500));captureFixtureView(window.attachedSheet?.contentView,name:"native-composer.png");state.showComposer=false;try await Task.sleep(for:.milliseconds(300))
            let original=window;window.performClose(nil);try nativeRequire(!window.isVisible);try nativeRequire(!applicationShouldHandleReopen(NSApp,hasVisibleWindows:false));try nativeRequire(self.window===original && window.isVisible)
            let settings=NSHostingView(rootView:NativeSettingsView(state:state));settings.frame=NSRect(x:0,y:0,width:700,height:650);try nativeRequire(settings.fittingSize.height>0);settings.layoutSubtreeIfNeeded();captureFixtureView(settings,name:"native-settings.png")
            try await runVisualChecks()
            print("Native SwiftUI window, isolated document/math, picker, download, Quick Look, PDF pagination (\(pdf.pageCount) pages), Settings and hide/reopen passed")
            print("Physical printer delivery is not tested")
            try? Data("Native window/document/math/picker/download/QL/PDF/settings/hide-reopen passed. PDF pages: \(pdf.pageCount). Physical printer delivery untested.".utf8).write(to:root.appendingPathComponent(".local/native-window-check.txt"))
            try? FileManager.default.removeItem(at:download);try? FileManager.default.removeItem(at:file)
            NSApp.terminate(nil)
        } catch {
            let report = "Native window check failed: " + error.localizedDescription
            print(report)
            try? Data(report.utf8).write(to: root.appendingPathComponent(".local/native-window-check-failure.txt"))
            exit(1)
        }
    }
#endif
    func alert(_ message: String) { DispatchQueue.main.async { let alert = NSAlert(); alert.messageText = "Claudex Workbench"; alert.informativeText = message; alert.runModal() } }
}
struct WorkspaceWindowAccessor:NSViewRepresentable {
    let delegate:Workbench
    final class Accessor:NSView {
        weak var owner:Workbench?
        override func viewDidMoveToWindow(){super.viewDidMoveToWindow();if let window {owner?.registerWindow(window)}}
    }
    func makeNSView(context:Context)->Accessor {let view=Accessor();view.owner=delegate;return view}
    func updateNSView(_ view:Accessor,context:Context){view.owner=delegate;if let window=view.window{delegate.registerWindow(window)}}
}
@main struct NativeWorkbenchApp:App {
    init(){WorkbenchLauncher.handleCLI()}
    @NSApplicationDelegateAdaptor(Workbench.self) private var delegate
    var body:some Scene {
        Window("Claudex Workbench",id:"workspace") {
            NativeWorkspaceView(state:delegate.state)
                .background(WorkspaceWindowAccessor(delegate:delegate))
                .task {await delegate.state.start()}
        }.defaultSize(width:1250,height:850).defaultLaunchBehavior(.presented)
            .commands {
                SidebarCommands()
                CommandGroup(replacing:.newItem) {
                    Button("새 작업…") { delegate.newJob() }.keyboardShortcut("n")
                        .disabled(!delegate.state.connected || delegate.state.showComposer)
                }
                CommandGroup(after:.saveItem) {
                    Menu("결과 내보내기") {
                        Button("Markdown…") { delegate.exportSelected("md") }
                        Button("결과 묶음 ZIP…") { delegate.exportSelected("zip") }
                        Button("PDF…") { delegate.printReport(mode:"pdf") }
                    }.disabled(delegate.state.selectedID == nil || !delegate.state.connected)
                }
                CommandGroup(replacing:.printItem) {
                    Button("보고서 인쇄…") { delegate.printSelected() }.keyboardShortcut("p")
                        .disabled(delegate.state.selectedID == nil || !delegate.state.connected)
                }
                CommandGroup(after:.sidebar) {
                    Button(delegate.state.documentPanelVisible ? "문서 패널 숨기기" : "문서 패널 보기") {
                        NotificationCenter.default.post(name:Notification.Name("ClaudexToggleDocument"),object:nil)
                    }.keyboardShortcut("d",modifiers:[.command,.shift])
                        .disabled(delegate.state.selectedID == nil || delegate.state.job.isNull)
                }
                CommandGroup(after:.windowArrangement) {
                    Button("작업실 열기") { delegate.showWorkspace() }
                }
                CommandMenu("작업") {
                    Button("작업 검색") { delegate.searchJobs() }.keyboardShortcut("f")
                    Button("요청 제출") { delegate.submitRequest() }.keyboardShortcut(.return)
                        .disabled(!delegate.state.connected || delegate.state.busy)
                }
            }
        Settings {NativeSettingsView(state:delegate.state)}
    }
}
struct WorkbenchLauncher {
    @MainActor static func handleCLI() {
#if CLAUDEX_CHECKS
if CommandLine.arguments.contains("--window-check") {
    let env=ProcessInfo.processInfo.environment
    let fixturePath=URL(fileURLWithPath:env["CLAUDEX_NATIVE_FIXTURE_ROOT"] ?? "/").resolvingSymlinksInPath().path
    let tempPath=FileManager.default.temporaryDirectory.resolvingSymlinksInPath().path
    guard fixturePath.hasPrefix(tempPath+"/") || fixturePath.hasPrefix("/private/tmp/") else {print("Window check requires a temporary fixture root");exit(1)}
    guard env["CLAUDEX_NATIVE_FIXTURE"]=="1",let root=env["CLAUDEX_NATIVE_FIXTURE_ROOT"],root.hasPrefix("/"),FileManager.default.fileExists(atPath:root+"/.local/native-token"),let raw=env["CLAUDEX_NATIVE_FIXTURE_URL"],let url=URL(string:raw),url.scheme=="http",url.host=="127.0.0.1",let port=url.port,port>0,port != 8769 else {print("Window check requires an isolated fixture root and URL");exit(1)}
}
#endif
if CommandLine.arguments.contains("--trash-items") {
    let fm = FileManager.default, native = Workbench(); var moved = 0
    do {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard data.count <= 200000, let paths = try JSONSerialization.jsonObject(with:data) as? [String], !paths.isEmpty, paths.count <= 10000, Set(paths).count == paths.count else { throw NSError(domain:"Workbench",code:1) }
        let base = native.root.appendingPathComponent(".local").standardizedFileURL
        let urls = try paths.map { path -> URL in
            let url = URL(fileURLWithPath:path).standardizedFileURL
            guard url.path.hasPrefix(base.path+"/"), fm.fileExists(atPath:url.path) else { throw NSError(domain:"Workbench",code:1) }
            let relative = String(url.path.dropFirst(base.path.count+1))
            let allowed = relative.range(of:"^runs/[a-f0-9]{32}/.+\\.stderr\\.log$",options:.regularExpression) != nil || relative.range(of:"^backups/workbench-[^/]+\\.zip$",options:.regularExpression) != nil || relative.range(of:"^macos-build/before-native-[^/]+\\.app$",options:.regularExpression) != nil
            guard allowed else { throw NSError(domain:"Workbench",code:1) }
            var ancestor = url
            while ancestor.path.hasPrefix(base.path) {
                if try ancestor.resourceValues(forKeys:[.isSymbolicLinkKey]).isSymbolicLink == true { throw NSError(domain:"Workbench",code:1) }
                if ancestor == base { break }; ancestor.deleteLastPathComponent()
            }
            return url
        }
        for url in urls { try fm.trashItem(at:url,resultingItemURL:nil); moved += 1 }
        let output = try JSONSerialization.data(withJSONObject:["moved":moved]); print(String(data:output,encoding:.utf8)!)
    } catch { print("{\"moved\":\(moved),\"error\":\"일부 항목을 옮기지 못했습니다. 저장 공간을 새로 확인하세요.\"}") }
    exit(0)
}
#if CLAUDEX_CHECKS
if CommandLine.arguments.contains("--self-check") {
    let fixture = Data(#"{"active":0,"waiting":0,"questions":1,"notifications":[{"id":2,"at":1,"kind":"question","status":""}],"notification_enabled":false}"#.utf8)
    let status = try! JSONDecoder().decode(Status.self, from: fixture)
    try! WorkbenchState.selfCheck()
    WorkbenchState.connectionSelfCheck()
    do { try WorkbenchState.sidebarSelfCheck() } catch { print(error.localizedDescription); exit(1) }
    try! workflowSelfCheck()
    try! nativeChatSelfCheck()
    nativeQuotaSelfCheck()
    precondition(nativeRequiredFilePaths(" /tmp/fixture.pdf \n/tmp/fixture.pdf\n\n/tmp/notes.md") == ["/tmp/fixture.pdf", "/tmp/notes.md"])
    precondition(nativeRequiredFilePaths((0..<110).map { "/tmp/file-\($0)" }.joined(separator: "\n")).count == 100)
    precondition(status.questions == 1 && status.notifications.first?.id == 2)
    let native = Workbench()
    precondition(native.validPreviewEndpoint("/api/artifacts/"+String(repeating:"a",count:32)+"/fixture.pdf"))
    precondition(!native.validPreviewEndpoint("https://example.org/file.pdf"))
    precondition(!native.validPreviewEndpoint("//example.org/file.pdf"))
    precondition(!native.validPreviewEndpoint("/api/jobs/invalid/source"))
    precondition(native.quitAlert(canStop:false,connected:true).buttons.map { $0.title } == ["앱만 종료","취소"])
    precondition(native.quitAlert(canStop:true,connected:true).buttons.map { $0.title } == ["앱과 서버 종료","앱만 종료","취소"])
    print("Native status, preview boundary and quit choices passed")
    exit(0)
}
#endif
    }
}
