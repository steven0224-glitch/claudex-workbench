import Foundation
import Observation

// Fixture/window-check switches live only in the CLAUDEX_CHECKS build; release builds see constant false/nil.
#if CLAUDEX_CHECKS
let nativeWindowCheck = CommandLine.arguments.contains("--window-check")
let nativeFixtureEnvironment = ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE"] == "1"
let nativeVisualCheckEnvironment = ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_VISUAL_CHECK"] == "1"
let nativeFixtureRoot = nativeWindowCheck ? ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE_ROOT"] : nil
let nativeFixtureURLString = nativeWindowCheck ? ProcessInfo.processInfo.environment["CLAUDEX_NATIVE_FIXTURE_URL"] : nil
#else
let nativeWindowCheck = false
let nativeFixtureEnvironment = false
let nativeVisualCheckEnvironment = false
let nativeFixtureRoot: String? = nil
let nativeFixtureURLString: String? = nil
#endif

// Heterogeneous backend records retain their original types, including form answers.
enum JSONValue: Codable, Sendable, Equatable, Hashable, ExpressibleByNilLiteral, ExpressibleByBooleanLiteral, ExpressibleByIntegerLiteral, ExpressibleByFloatLiteral, ExpressibleByStringLiteral, ExpressibleByArrayLiteral, ExpressibleByDictionaryLiteral {
    case null, bool(Bool), number(Double), string(String), array([JSONValue]), object([String: JSONValue])
    init(nilLiteral: ()) { self = .null }
    init(booleanLiteral value: Bool) { self = .bool(value) }
    init(integerLiteral value: Int) { self = .number(Double(value)) }
    init(floatLiteral value: Double) { self = .number(value) }
    init(stringLiteral value: String) { self = .string(value) }
    init(arrayLiteral elements: JSONValue...) { self = .array(elements) }
    init(dictionaryLiteral elements: (String, JSONValue)...) { self = .object(Dictionary(elements, uniquingKeysWith: { _, last in last })) }
    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }
    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .string(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        }
    }
    subscript(_ key: String) -> JSONValue {
        get { object[key] ?? .null }
        set { var value = object; value[key] = newValue; self = .object(value) }
    }
    var string: String { if case .string(let v) = self { return v }; return "" }
    var bool: Bool { if case .bool(let v) = self { return v }; return false }
    var double: Double { if case .number(let v) = self { return v }; return 0 }
    var int: Int { let n = double; return n.isFinite && n >= Double(Int.min) && n < Double(Int.max) ? Int(n) : 0 }
    var array: [JSONValue] { if case .array(let v) = self { return v }; return [] }
    var object: [String: JSONValue] { if case .object(let v) = self { return v }; return [:] }
    var isNull: Bool { self == .null }
    var pretty: String { let encoder = JSONEncoder(); encoder.outputFormatting = [.prettyPrinted, .sortedKeys]; return (try? encoder.encode(self)).flatMap { String(data: $0, encoding: .utf8) } ?? "" }
}
typealias JSONObject = [String: JSONValue]

struct JobSummary: Identifiable, Codable, Sendable, Equatable {
    let id: String
    var title: String, project: String, status: String, phase: String, lead: String
    var created: Double, updated: Double
    var archived: Bool
    var parentID: String?
    init(_ value: JSONValue) {
        id = value["id"].string; title = value["title"].string; project = value["project"].string
        status = value["status"].string; phase = value["phase"].string; lead = value["lead"].string
        created = value["created"].double; updated = value["updated"].double; archived = value["archived"].bool
        parentID = value["parent_id"].isNull ? nil : value["parent_id"].string
    }
    init(from decoder: Decoder) throws { self.init(try JSONValue(from: decoder)) }
}

struct JobDraft: Codable, Equatable, Sendable {
    var request = "", project = "", kind = "auto", lead = "auto", review = "auto", approvalMode = "scoped"
    var tier = "orchestrated", claudeModel = "fable", claudeEffort = "high", codexModel = "gpt-6-astra", codexEffort = "high"
    var requiredFiles = "", allowEdit = false, subagents = true, minutes = 60, calls = 12
    init() {}
    init(legacy v: JSONValue) {
        self.init()
        for (key, path) in [("request",\Self.request),("project",\Self.project),("kind",\Self.kind),("lead",\Self.lead),("review-mode",\Self.review),("approval-mode",\Self.approvalMode),("tier",\Self.tier),("claude-model",\Self.claudeModel),("claude-effort",\Self.claudeEffort),("codex-model",\Self.codexModel),("codex-effort",\Self.codexEffort),("required-files",\Self.requiredFiles)] {
            if case .string(let text) = v[key], text.count <= 200_000 { self[keyPath:path] = text }
        }
        if case .bool(let b) = v["allow-edit"] { allowEdit = b }
        if case .bool(let b) = v["subagents"] { subagents = b }
        if let n = Int(v["budget-minutes"].string) { minutes = n }
        if let n = Int(v["budget-calls"].string) { calls = n }
    }
    var legacy: JSONValue {
        ["request":.string(request),"project":.string(project),"kind":.string(kind),"lead":.string(lead),"review-mode":.string(review),"approval-mode":.string(approvalMode),"tier":.string(tier),"claude-model":.string(claudeModel),"claude-effort":.string(claudeEffort),"codex-model":.string(codexModel),"codex-effort":.string(codexEffort),"required-files":.string(requiredFiles),"allow-edit":.bool(allowEdit),"subagents":.bool(subagents),"budget-minutes":.string(String(minutes)),"budget-calls":.string(String(calls))]
    }
    var body: JSONValue {
        let aliases = ["sol":"gpt-6.1-sol","astra":"gpt-6-astra","luna":"gpt-6-luna"]
        let model = codexModel.trimmingCharacters(in:.whitespacesAndNewlines)
        return ["request":.string(request),"project":.string(project),"kind":.string(kind),"lead":.string(lead),"review":.string(review),"approval_mode":.string(approvalMode),"allow_edit":.bool(allowEdit),"required_files":.array(requiredFiles.split(whereSeparator: \.isNewline).map { .string($0.trimmingCharacters(in:.whitespaces)) }.filter { !$0.string.isEmpty }),"limits":["minutes":.number(Double(minutes)),"calls":.number(Double(calls))],"execution":["tier":.string(tier),"claude":["model":.string(claudeModel.trimmingCharacters(in:.whitespaces)),"effort":.string(claudeEffort)],"codex":["model":.string(aliases[model.lowercased()] ?? model),"effort":.string(codexEffort)],"subagents":.bool(subagents)]]
    }
}

struct APIError: Error, LocalizedError, Sendable {
    let status: Int, message: String
    var payload: JSONValue = .null
    var errorDescription: String? { message }
    var quotaWarning: Bool { status == 409 && payload["quota_warning"].bool }
}

private final class LocalRedirectGuard: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    let origin: URL
    init(origin: URL) { self.origin = origin }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        let u = request.url
        completionHandler(u?.scheme == origin.scheme && u?.host == origin.host && u?.port == origin.port ? request : nil)
    }
}

@MainActor @Observable final class WorkbenchState {
    let root: URL, baseURL: URL
    var jobs: [JobSummary] = []
    private(set) var pinnedJobIDs: Set<String> = []
    private(set) var quotaRecoveryNotificationsEnabled = false
    var onQuotaRecovered: (([String]) -> Void)?
    var onQuotaRecoveryNotifications: ((Bool) -> Void)?
    @ObservationIgnored private var quotaObservations: [String: (remaining: Double, seen: Double)] = [:]
    var selectedID: String?
    var detail: JSONValue = .null
    var workflow: JSONValue = .null
    var quota: JSONValue = .null
    var providers: JSONValue = .null
    var questions: [JSONValue] = []
    var limit = 2
    var connected = false
    var connectionError: String?
    var error: String?
    var busy = false
    var refreshing = false
    var searchQuery = ""
    var searchMatches: [JSONValue] = []
    var searching = false
    var statusFilter = "all"
    var archiveFilter = "active"
    var projectFilter = ""
    var selectedTab = "timeline"
    var documentPanelVisible = false
    var showComposer = false
    var showSettings = false
    var searchFocusRequest = 0
    var draft = JobDraft()
    var profiles: JSONValue = [:]
    var answerDrafts: JSONValue = [:]
    var instructionDrafts: JSONValue = [:]
    var followupDrafts: [String: JSONValue] = [:]
    var quotaWarning: String?
    var nativeStatus: JSONValue = .null
    var documentRequest: JSONValue = .null
    var onPickFiles: ((Bool, @escaping ([String]) -> Void) -> Void)?
    var onPreview: ((String, String) -> Void)?
    var onPreviewFile: ((String) -> Void)?
    var onDownload: ((String, String) -> Void)?
    var onPrint: ((String) -> Void)?
    var onNotifications: ((Bool) -> Void)?
    var onReconnect: (() -> Void)?
    private let session: URLSession
    @ObservationIgnored private var selectionGeneration = 0
    @ObservationIgnored private var searchGeneration = 0
    @ObservationIgnored private var dataGeneration = 0
    @ObservationIgnored private var started = false
    @ObservationIgnored private var legacyImported = false
    @ObservationIgnored private var hasSavedCompose = false
    @ObservationIgnored private var questionsLoaded = false
    @ObservationIgnored private var persistedDrafts: JSONValue = [:]
    @ObservationIgnored private var pendingLegacyImport = false
    @ObservationIgnored private var refreshPending = false
    private var preferencesURL: URL { root.appendingPathComponent(".local/native-ui.json") }

    init(root: URL, fixtureBaseURL: URL? = nil) {
        self.root = root
        if let fixtureBaseURL {
            precondition(nativeFixtureEnvironment && fixtureBaseURL.scheme == "http" && fixtureBaseURL.host == "127.0.0.1" && fixtureBaseURL.port != nil && fixtureBaseURL.port != 8769, "Fixture transport must explicitly target an isolated loopback server")
            baseURL = fixtureBaseURL
        } else { baseURL = URL(string:"http://127.0.0.1:8769")! }
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 60; config.timeoutIntervalForResource = 120
        config.httpShouldSetCookies = false; config.urlCache = nil
        session = URLSession(configuration:config,delegate:LocalRedirectGuard(origin:baseURL),delegateQueue:nil)
        if let bytes = try? Data(contentsOf: preferencesURL), let saved = try? JSONDecoder().decode(JSONValue.self,from:bytes) {
            if !saved["compose"].isNull { draft = JobDraft(legacy:saved["compose"]); hasSavedCompose = saved["hasSavedCompose"].isNull ? saved["legacyImported"].bool : saved["hasSavedCompose"].bool }
            profiles = saved["projects"].isNull ? [:] : saved["projects"]
            answerDrafts = saved["drafts"].isNull ? [:] : saved["drafts"]; persistedDrafts = answerDrafts
            selectedID = saved["selected"].string.isEmpty ? nil : saved["selected"].string
            legacyImported = saved["legacyImported"].bool
            pinnedJobIDs = Set(saved["pinnedJobs"].array.map(\.string).filter(Self.validJobID))
            quotaRecoveryNotificationsEnabled = saved["quotaRecoveryNotifications"].bool
        }
    }
    var job: JSONValue { detail["job"] }
    var events: [JSONValue] { detail["events"].array }
    var selectedQuestions: [JSONValue] { detail["questions"].array }
    var artifacts: [String] { detail["artifacts"].array.map(\.string) }
    var preferences: JSONValue { ["compose":draft.legacy,"projects":profiles] }
    var projectPaths: [String] { Array(Set(jobs.map(\.project) + profiles.object.keys)).sorted() }
    var visibleJobs: [JobSummary] {
        let matches = Set(searchMatches.map { $0["id"].string })
        let filtered = jobs.filter { j in
            (statusFilter == "all" || statusFilter.isEmpty || j.status == statusFilter) &&
            (projectFilter.isEmpty || j.project == projectFilter) &&
            (archiveFilter == "all" || (archiveFilter == "archived" ? j.archived : !j.archived)) &&
            (searchQuery.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || matches.contains(j.id))
        }
        return filtered.filter { pinnedJobIDs.contains($0.id) } + filtered.filter { !pinnedJobIDs.contains($0.id) }
    }
    func togglePin(_ id: String) {
        guard Self.validJobID(id), jobs.contains(where: { $0.id == id }) else { return }
        if pinnedJobIDs.contains(id) { pinnedJobIDs.remove(id) } else { pinnedJobIDs.insert(id) }
        savePreferences()
    }
    func setQuotaRecoveryNotifications(_ enabled: Bool) {
        quotaRecoveryNotificationsEnabled = enabled
        quotaObservations.removeAll()
        savePreferences()
    }
    func applyQuota(_ value: JSONValue, now: Double = Date().timeIntervalSince1970) {
        quota = value
        guard quotaRecoveryNotificationsEnabled else { quotaObservations.removeAll(); return }
        var recovered: [String] = []
        for provider in ["claude", "codex"] {
            let data = value[provider]
            for window in data["windows"].array {
                let name = window["window"].string
                guard !name.isEmpty,
                      let remaining = nativeQuotaRemaining(window, providerLevel: data["level"].string, now: now),
                      window["status"].string != "unknown" else { continue }
                let observed = window["seen_at"].isNull ? data["seen_at"] : window["seen_at"]
                guard case .number(let seen) = observed, seen.isFinite, seen > 0, seen <= now, now - seen <= 600 else { continue }
                let key = provider + ":" + name
                let previous = quotaObservations[key]
                guard previous == nil || seen > previous!.seen else { continue }
                quotaObservations[key] = (remaining, seen)
                if let previous, previous.remaining <= 10, remaining > 10, window["status"].string != "rejected" {
                    let label = ["5h": "5시간", "7d": "주간", "7d-fable": "Fable 주간"][name] ?? name
                    recovered.append("\(provider == "claude" ? "Claude" : "Codex") · \(label) \(Int(remaining.rounded()))% 남음")
                }
            }
        }
        if !recovered.isEmpty { onQuotaRecovered?(recovered) }
    }
    private func requestData(_ path: String, body: JSONValue? = nil) async throws -> Data {
        guard path.hasPrefix("/api/"), !path.contains("#"), let url = URL(string:path,relativeTo:baseURL)?.absoluteURL,
              url.scheme == baseURL.scheme, url.host == baseURL.host, url.port == baseURL.port else { throw APIError(status:0,message:"잘못된 앱 요청입니다.") }
        let token = try String(contentsOf:root.appendingPathComponent(".local/native-token"),encoding:.utf8).trimmingCharacters(in:.whitespacesAndNewlines)
        guard !token.isEmpty else { throw APIError(status:403,message:"앱 연결 정보를 다시 읽어주세요.") }
        var req = URLRequest(url:url); req.setValue("Bearer " + token,forHTTPHeaderField:"Authorization")
        if let body {
            let data = try JSONEncoder().encode(body)
            guard data.count <= 200_000 else { throw APIError(status:400,message:"요청이 너무 큽니다. 입력 내용을 줄여주세요.") }
            req.httpMethod = "POST"; req.httpBody = data
            req.setValue("application/json",forHTTPHeaderField:"Content-Type"); req.setValue(baseURL.absoluteString,forHTTPHeaderField:"Origin")
        }
        let (bytes,response) = try await session.data(for:req)
        guard let http = response as? HTTPURLResponse else { throw APIError(status:0,message:"서버 응답을 확인할 수 없습니다.") }
        let value = try? JSONDecoder().decode(JSONValue.self,from:bytes)
        guard (200..<300).contains(http.statusCode) else { throw APIError(status:http.statusCode,message:value?["error"].string.nilIfEmpty ?? "서버 요청을 처리하지 못했습니다.",payload:value ?? .null) }
        return bytes
    }
    private func request(_ path: String, body: JSONValue? = nil) async throws -> JSONValue {
        let bytes = try await requestData(path,body:body)
        guard let value = try? JSONDecoder().decode(JSONValue.self,from:bytes) else { throw APIError(status:200,message:"서버 응답 형식이 올바르지 않습니다.") }
        return value
    }
    func fetchText(_ path: String) async throws -> String {
        let bytes = try await requestData(path)
        guard bytes.count <= 1_000_000, let value = String(data:bytes,encoding:.utf8) else { throw APIError(status:200,message:"텍스트 문서를 읽을 수 없거나 1 MB를 넘습니다. 다운로드로 확인하세요.") }
        return value
    }
    func fetch(_ path: String) async throws -> JSONValue { try await request(path) }
    @discardableResult func mutate(_ path: String, body: JSONValue = [:], refreshAfter: Bool = true) async throws -> JSONValue {
        guard !busy else { throw APIError(status:409,message:"앞선 요청을 처리하고 있습니다. 잠시 기다려주세요.") }
        busy = true; defer { busy = false }
        let value = try await request(path,body:body)
        if refreshAfter { await refresh() }
        return value
    }
    @discardableResult func post(_ path: String, body: JSONValue = [:], refreshAfter: Bool = true) async throws -> JSONValue { try await mutate(path,body:body,refreshAfter:refreshAfter) }
    private static func isCancelledRequest(_ failure: Error) -> Bool {
        failure is CancellationError || (failure as? URLError)?.code == .cancelled
    }
    func recordActionFailure(_ failure: Error) {
        guard !Self.isCancelledRequest(failure) else { return }
        error = failure.localizedDescription
    }
    func perform(_ operation: () async throws -> Void) async {
        do { try await operation() } catch { recordActionFailure(error) }
    }
    func start() async {
        guard !started else { return }; started = true; defer { started = false }
        while !Task.isCancelled {
            await refresh()
            if baseURL.port != 8769 && nativeFixtureEnvironment && nativeVisualCheckEnvironment { break }
            // ponytail: bounded polling; use the existing NDJSON stream if lower latency becomes necessary.
            do { try await Task.sleep(for: .seconds(connected ? 4 : 8)) } catch { break }
        }
    }
    func refresh() async {
        guard !refreshing else { refreshPending = true; return }; refreshing = true
        defer { refreshing = false; if refreshPending { refreshPending = false; Task { await self.refresh() } } }
        let epoch = dataGeneration
        do {
            let data = try await fetch("/api/jobs?summary=1")
            guard epoch == dataGeneration else { return }
            jobs = data["jobs"].array.map(JobSummary.init); questions = data["questions"].array
            applyQuota(data["quota"]); providers = data["providers"]; if (1...4).contains(data["limit"].int) { limit = data["limit"].int }
            questionsLoaded = true; pruneAnswerDrafts()
            if pendingLegacyImport { pendingLegacyImport = false; legacyImported = true; savePreferences() }
            if selectedID == nil || !jobs.contains(where: { $0.id == selectedID }) {
                selectedID = jobs.first(where:{ !$0.archived })?.id ?? jobs.first?.id
                selectionGeneration += 1; detail = .null; workflow = .null; documentRequest = .null
            }
            if let id = selectedID { try await loadDetail(id, generation:selectionGeneration, epoch:epoch) }
            if let status = try? await fetch("/api/native/status"), epoch == dataGeneration { nativeStatus = status }
            guard epoch == dataGeneration else { return }
            recordConnectionSuccess()
        } catch {
            guard epoch == dataGeneration, !Self.isCancelledRequest(error) else { return }; recordConnectionFailure(error.localizedDescription)
        }
    }
    func recordConnectionSuccess() { connected = true; connectionError = nil }
    func recordConnectionFailure(_ message: String) { connected = false; connectionError = message }
    private func loadDetail(_ id: String, generation: Int, epoch: Int) async throws {
        let after = detail["job"]["id"].string == id ? events.map { $0["id"].int }.max() ?? 0 : 0
        let value = try await fetch("/api/jobs/\(id)?paged=1&after=\(after)")
        guard selectedID == id, generation == selectionGeneration, epoch == dataGeneration else { return }
        var merged = value
        merged["events"] = .array(Self.mergeEvents(events,value["events"].array))
        if after > 0 { merged["has_older"] = detail["has_older"] }
        detail = merged
        let flow = try await fetch("/api/jobs/\(id)/workflow")
        guard selectedID == id, generation == selectionGeneration, epoch == dataGeneration else { return }
        workflow = flow
    }
    func selectJob(_ id: String) async {
        guard Self.validJobID(id) else { return }
        if id != selectedID { selectedID = id; detail = .null; workflow = .null; documentRequest = .null; selectedTab = "timeline" }
        selectionGeneration += 1; let generation = selectionGeneration, epoch = dataGeneration
        do { try await loadDetail(id,generation:generation,epoch:epoch); savePreferences() }
        catch { if selectedID == id && generation == selectionGeneration { recordActionFailure(error) } }
    }
    func search(_ query: String) async {
        searchQuery = query; searchGeneration += 1; let seq = searchGeneration, epoch = dataGeneration
        let text = query.trimmingCharacters(in:.whitespacesAndNewlines)
        if text.isEmpty { searching = false; searchMatches = []; return }
        searching = true
        do {
            try await Task.sleep(for:.milliseconds(250)); guard seq == searchGeneration, !Task.isCancelled else { return }
            let result = try await fetch("/api/search?q=" + Self.query(text))
            guard seq == searchGeneration, epoch == dataGeneration else { return }
            searchMatches = result["matches"].array; searching = false
        } catch { if seq == searchGeneration { searching = false; recordActionFailure(error) } }
    }
    func loadOlder() async {
        guard let id = selectedID, let before = events.map({ $0["id"].int }).min() else { return }
        let generation = selectionGeneration
        await perform {
            let page = try await fetch("/api/jobs/\(id)/history?before=\(before)")
            guard selectedID == id, generation == selectionGeneration else { return }
            detail["events"] = .array(Self.mergeEvents(events,page["events"].array)); detail["has_older"] = page["has_older"]
        }
    }
    func refreshWorkflow() async {
        guard let id = selectedID else { return }; let generation = selectionGeneration
        await perform { let value = try await fetch("/api/jobs/\(id)/workflow"); if selectedID == id && generation == selectionGeneration { workflow = value } }
    }
    func createJob(acknowledgeQuota: Bool = false) async {
        guard !busy else { return }
        var body = draft.body; if acknowledgeQuota { body["acknowledge_quota"] = true }
        let submittedDraft = draft
        do {
            let result = try await mutate("/api/jobs",body:body,refreshAfter:false)
            quotaWarning = nil; showComposer = false
            if draft == submittedDraft { draft.request = ""; draft.requiredFiles = ""; saveDraft() }
            await selectJob(result["id"].string); await refresh()
        } catch let e as APIError where e.quotaWarning { quotaWarning = e.message }
        catch { recordActionFailure(error) }
    }
    func jobAction(_ action: String, body: JSONValue = [:]) async {
        guard let id = selectedID, ["stop","resume","extend-review","archive","instruction","decision","limits","restore","science"].contains(action) else { return }
        await perform { _ = try await mutate("/api/jobs/\(id)/\(action)",body:body) }
    }
    func answer(_ question: JSONValue, text: String, values: JSONValue = [:], approved: Bool = true) async {
        let id = question["job"].string.nilIfEmpty ?? selectedID ?? "", qid = question["id"].string
        guard Self.validJobID(id), !qid.isEmpty else { return }
        await perform {
            _ = try await mutate("/api/jobs/\(id)/answer",body:["question":.string(qid),"answer":["text":.string(text),"values":values,"approved":.bool(approved)]])
            var d = answerDrafts.object; d.removeValue(forKey:qid); answerDrafts = .object(d); savePreferences()
        }
    }
    func followup(_ body: JSONValue) async {
        guard let id = selectedID else { return }
        await perform { let result = try await mutate("/api/jobs/\(id)/followup",body:body,refreshAfter:false); await selectJob(result["id"].string); await refresh() }
    }
    func setLimit(_ value: Int) async { await perform { _ = try await mutate("/api/settings",body:["limit":.number(Double(value))]) } }
    func refreshQuota() async { await perform { let result = try await mutate("/api/quota/refresh",refreshAfter:false); applyQuota(result["quota"]) } }
    func restoreBackup(_ name: String) async {
        await perform {
            let result = try await mutate("/api/backup/restore",body:["name":.string(name)],refreshAfter:false)
            dataGeneration += 1; selectionGeneration += 1; searchGeneration += 1
            selectedID = nil; detail = .null; workflow = .null; documentRequest = .null; searchQuery = ""; searchMatches = []; searching = false
            if !result["preferences"]["compose"].isNull { draft = JobDraft(legacy:result["preferences"]["compose"]); hasSavedCompose = true }
            if !result["preferences"]["projects"].isNull { profiles = result["preferences"]["projects"] }
            answerDrafts = [:]; persistedDrafts = [:]; instructionDrafts = [:]; followupDrafts = [:]; questions = []; questionsLoaded = false; savePreferences(); await refresh()
        }
    }
    func saveDraft() { hasSavedCompose = true; savePreferences() }
    func cloneSelected() {
        guard !job.isNull else { return }
        var copy = JobDraft(); copy.request = job["request"].string; copy.project = job["project"].string
        copy.kind = job["kind"].string; copy.lead = job["lead"].string; copy.review = job["review"].string
        copy.requiredFiles = job["required_files"].array.map(\.string).joined(separator:"\n")
        let execution = job["execution"]
        if !execution.isNull { copy.tier = execution["tier"].string; copy.claudeModel = execution["claude"]["model"].string; copy.claudeEffort = execution["claude"]["effort"].string; copy.codexModel = execution["codex"]["model"].string; copy.codexEffort = execution["codex"]["effort"].string; copy.subagents = execution["subagents"].bool }
        if !job["limits"].isNull { copy.minutes = job["limits"]["minutes"].int; copy.calls = job["limits"]["calls"].int }
        copy.allowEdit = false; draft = copy; saveDraft(); showComposer = true
    }
    func clearDrafts() { draft = JobDraft(); answerDrafts = [:]; persistedDrafts = [:]; instructionDrafts = [:]; followupDrafts = [:]; quotaWarning = nil; saveDraft() }
    func saveProjectProfile() {
        guard !draft.project.isEmpty else { return }; var profile = draft.legacy.object
        for key in ["request","allow-edit","approval-mode"] { profile.removeValue(forKey:key) }
        profiles[draft.project] = .object(profile); savePreferences()
    }
    func loadProjectProfile(_ path: String) {
        guard !profiles[path].isNull else { return }
        var merged = draft.legacy.object; for (key,value) in profiles[path].object { merged[key] = value }
        draft = JobDraft(legacy:.object(merged)); draft.allowEdit = false; saveDraft()
    }
    func deleteProjectProfile(_ path: String) { var p = profiles.object; p.removeValue(forKey:path); profiles = .object(p); savePreferences() }
    func importLegacyPreferences(_ value: JSONValue) {
        guard !legacyImported else { return }
        if !hasSavedCompose, !value["compose"].isNull { draft = JobDraft(legacy:value["compose"]); hasSavedCompose = true }
        var p = profiles.object; for (key,v) in value["projects"].object where p[key] == nil { p[key] = v }; profiles = .object(p)
        // Import only records whose shape the legacy writer could persist; question metadata filters them before writing below.
        var d = answerDrafts.object
        for (key,v) in value["drafts"].object where d[key] == nil {
            if key.hasPrefix("finding:") || key.hasPrefix("limits:") || (!v["text"].isNull && !v["values"].isNull) { d[key] = v }
        }
        answerDrafts = .object(d)
        if selectedID == nil, Self.validJobID(value["selected"].string) { selectedID = value["selected"].string }
        var instructions = instructionDrafts.object
        for (key,text) in value["instructions"].object where instructions[key] == nil { instructions[key] = text }
        instructionDrafts = .object(instructions)
        if questionsLoaded { pruneAnswerDrafts(); legacyImported = true } else { pendingLegacyImport = true }
        savePreferences()
    }
    func saveAnswerDraft(_ question: JSONValue, text: String, values: JSONValue) {
        let id = question["id"].string; guard !id.isEmpty else { return }
        var drafts = answerDrafts.object; drafts.removeValue(forKey:id)
        if let safe = Self.safeAnswerDraft(question,text:text,values:values) { drafts[id] = safe }
        answerDrafts = .object(drafts); savePreferences()
    }
    func saveLocalDraft(_ key: String, value: JSONValue) {
        guard key.hasPrefix("finding:") || key.hasPrefix("limits:") else { return }; answerDrafts[key] = value; savePreferences()
    }
    func saveInstructionDraft(_ jobID: String, text: String) { instructionDrafts[jobID] = .string(text) }
    private func pruneAnswerDrafts() {
        let ids = Set(questions.map { $0["id"].string }); var values = answerDrafts.object
        for key in values.keys where !key.hasPrefix("finding:") && !key.hasPrefix("limits:") && !ids.contains(key) { values.removeValue(forKey:key) }
        for q in questions {
            let key = q["id"].string
            if let value = values[key] { values[key] = Self.safeAnswerDraft(q,text:value["text"].string,values:value["values"]) }
        }
        if answerDrafts != .object(values) { answerDrafts = .object(values); savePreferences() }
    }
    private func savePreferences() {
        do {
            var safe: JSONObject = questionsLoaded ? [:] : persistedDrafts.object
            for (key,value) in answerDrafts.object where key.hasPrefix("finding:") || key.hasPrefix("limits:") { safe[key] = value }
            for q in questions {
                let key = q["id"].string, value = answerDrafts[key]
                if !value.isNull { safe[key] = Self.safeAnswerDraft(q,text:value["text"].string,values:value["values"]) }
            }
            let value: JSONValue = ["compose":hasSavedCompose ? draft.legacy : .null,"hasSavedCompose":.bool(hasSavedCompose),"projects":profiles,"drafts":.object(safe),"selected":selectedID.map(JSONValue.string) ?? .null,"legacyImported":.bool(legacyImported),"pinnedJobs":.array(pinnedJobIDs.sorted().map(JSONValue.string)),"quotaRecoveryNotifications":.bool(quotaRecoveryNotificationsEnabled)]
            let bytes = try JSONEncoder().encode(value)
            try FileManager.default.createDirectory(at:preferencesURL.deletingLastPathComponent(),withIntermediateDirectories:true)
            try bytes.write(to:preferencesURL,options:[.atomic,.completeFileProtectionUnlessOpen])
            try FileManager.default.setAttributes([.posixPermissions:0o600],ofItemAtPath:preferencesURL.path)
            persistedDrafts = .object(safe)
        } catch { self.error = "초안을 저장하지 못했습니다. 내용을 복사해 보관하세요. " + error.localizedDescription }
    }
    func pickProject() { onPickFiles?(true) { [weak self] paths in guard let self, let path = paths.first else { return }; self.draft.project = path; self.saveDraft() } }
    func pickRequiredFiles() { onPickFiles?(false) { [weak self] paths in self?.appendRequiredFiles(paths) } }
    func appendRequiredFiles(_ paths: [String]) {
        var all = draft.requiredFiles.split(whereSeparator:\.isNewline).map(String.init)
        for path in paths.prefix(100) where !all.contains(path) && all.count < 100 {
            let url = URL(fileURLWithPath:path)
            if (try? url.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile) == true { all.append(path) }
        }
        draft.requiredFiles = all.joined(separator:"\n"); saveDraft()
    }
    func removeRequiredFile(_ path: String) {
        draft.requiredFiles = draft.requiredFiles.split(whereSeparator: \.isNewline)
            .filter { $0.trimmingCharacters(in: .whitespacesAndNewlines) != path }.joined(separator: "\n")
        saveDraft()
    }
    func showDocument(_ value: JSONValue) { documentRequest = value }
    nonisolated static func validJobID(_ id: String) -> Bool { id.count == 32 && id.allSatisfy { ("0"..."9").contains(String($0)) || ("a"..."f").contains(String($0)) } }
    nonisolated static func query(_ text: String) -> String { text.addingPercentEncoding(withAllowedCharacters:.alphanumerics) ?? "" }
    nonisolated static func mergeEvents(_ a: [JSONValue], _ b: [JSONValue]) -> [JSONValue] {
        var values: [Int:JSONValue] = [:]; for value in a + b where value["id"].int > 0 { values[value["id"].int] = value }
        return values.values.sorted { $0["id"].int < $1["id"].int }
    }
    nonisolated static func safeAnswerDraft(_ q: JSONValue, text: String, values: JSONValue) -> JSONValue? {
        if q["question_type"].string == "input" && !q["isSecret"].bool { return ["text":.string(text),"values":[:]] }
        if q["question_type"].string == "questions" {
            var safe: JSONObject = [:]
            for f in q["questions"].array where !f["isSecret"].bool {
                let key = f["id"].string.nilIfEmpty ?? f["question"].string
                if case .string = values[key] { safe[key] = values[key] }
            }
            return ["text":"","values":.object(safe)]
        }
        return nil
    }
#if CLAUDEX_CHECKS
    @MainActor static func sidebarSelfCheck() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let state = WorkbenchState(root: root)
        let a = String(repeating: "a", count: 32), b = String(repeating: "b", count: 32)
        state.jobs = [["id": JSONValue.string(a), "status": "completed"], ["id": .string(b), "status": "running"]].map { JobSummary(.object($0)) }
        state.draft.request = "Preserved draft"; state.saveDraft()
        state.togglePin(b)
        try nativeRequire(state.visibleJobs.map(\.id) == [b, a], "Pinned job must come first")
        let restored = WorkbenchState(root: root); restored.jobs = state.jobs
        try nativeRequire(restored.pinnedJobIDs == [b] && restored.draft.request == "Preserved draft", "Pin and existing draft must survive restart")
        state.statusFilter = "completed"
        try nativeRequire(state.visibleJobs.map(\.id) == [a], "Pins must respect filters")
        state.statusFilter = "all"; state.togglePin(b)
        try nativeRequire(state.visibleJobs.map(\.id) == [a, b], "Unpin must restore original order")
        state.togglePin("invalid")
        try nativeRequire(state.pinnedJobIDs.isEmpty)
        func snapshot(_ used: Double, _ seen: Double, status: String = "allowed", reset: Double = 20000) -> JSONValue {
            ["claude": ["windows": [["window": "5h", "used_pct": .number(used), "seen_at": .number(seen), "resets_at": .number(reset), "status": .string(status)]]]]
        }
        var notifications: [[String]] = []
        state.onQuotaRecovered = { notifications.append($0) }
        state.setQuotaRecoveryNotifications(true)
        state.applyQuota(snapshot(0, 10000), now: 10000)
        try nativeRequire(notifications.isEmpty, "Initial observation must be silent")
        state.applyQuota(snapshot(95, 10001), now: 10001)
        state.applyQuota(snapshot(0, 10001), now: 10002)
        state.applyQuota(snapshot(0, 9999), now: 10002)
        state.applyQuota(snapshot(0, 10002, status: "unknown"), now: 10002)
        state.applyQuota(snapshot(0, 10003, reset: 10002), now: 10003)
        state.applyQuota(snapshot(0, 10004), now: 11000)
        state.applyQuota(snapshot(0, 11001), now: 11000)
        try nativeRequire(notifications.isEmpty, "Cached, stale, future, unknown and expired observations must not alert")
        state.applyQuota(.null, now: 11000)
        state.applyQuota(snapshot(20, 11000), now: 11000)
        state.applyQuota(snapshot(20, 11000), now: 11001)
        try nativeRequire(notifications.count == 1 && notifications[0][0].contains("80%"), "Fresh recovery must alert exactly once")
        state.applyQuota(snapshot(95, 11002), now: 11002)
        state.setQuotaRecoveryNotifications(false)
        state.applyQuota(snapshot(0, 11003), now: 11003)
        try nativeRequire(notifications.count == 1 && !WorkbenchState(root: root).quotaRecoveryNotificationsEnabled, "Disabled recovery alert must stay silent and persist")
        print("Pinned jobs persist and respect filters; fresh quota recovery alerts once; stale/unknown/expired/disabled observations stay silent")
    }
    @MainActor static func connectionSelfCheck() {
        let state = WorkbenchState(root: FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString))
        precondition(state.selectedTab == "timeline")
        state.recordActionFailure(URLError(.cancelled))
        precondition(state.error == nil)
        state.error = "Synthetic action failure"
        state.recordActionFailure(CancellationError())
        state.recordActionFailure(URLError(.cancelled))
        precondition(state.error == "Synthetic action failure")
        precondition(!Self.isCancelledRequest(URLError(.cannotConnectToHost)))
        state.recordConnectionFailure("Synthetic connection failure")
        precondition(!state.connected && state.connectionError != nil && state.error == "Synthetic action failure")
        state.recordConnectionSuccess()
        precondition(state.connected && state.connectionError == nil && state.error == "Synthetic action failure")
        print("Cancelled requests stay silent; connection recovery clears only connection errors; conversation default passed")
    }
    nonisolated static func selfCheck() throws {
        let value = try JSONDecoder().decode(JSONValue.self,from:Data(#"{"flag":true,"n":2,"text":"hello","null":null,"items":[1,"a"]}"#.utf8))
        precondition(value["flag"].bool && value["n"].int == 2 && value["items"].array.count == 2 && value["missing"].isNull)
        let roundtrip = try JSONDecoder().decode(JSONValue.self,from:JSONEncoder().encode(value)); precondition(roundtrip == value)
        var draft = JobDraft(); draft.request = "Synthetic request"; draft.codexModel = "sol"; draft.requiredFiles = "/tmp/a\n/tmp/b"
        precondition(draft.body["execution"]["codex"]["model"].string == "gpt-6.1-sol")
        precondition(JobDraft(legacy:draft.legacy) == draft && draft.body["required_files"].array.count == 2)
        let secret: JSONValue = ["question_type":"input","isSecret":true]
        precondition(safeAnswerDraft(secret,text:"never persist",values:[:]) == nil)
        precondition(safeAnswerDraft(["question_type":"form"],text:"",values:["password":"never persist"]) == nil)
        let multi: JSONValue = ["question_type":"questions","questions":[["id":"public"],["id":"private","isSecret":true]]]
        precondition(safeAnswerDraft(multi,text:"",values:["public":"keep","private":"drop"])?["values"] == ["public":"keep"])
        let merged = mergeEvents([["id":2,"text":"old"]],[["id":1],["id":2,"text":"new"]])
        precondition(merged.count == 2 && merged[1]["text"].string == "new")
        precondition(validJobID(String(repeating:"a",count:32)) && !validJobID("../../"))
        precondition(query("a&b=/") == "a%26b%3D%2F")
        print("Native JSON, draft, secret filtering, event merge and request validation passed")
    }
#endif
}
private extension String { var nilIfEmpty: String? { isEmpty ? nil : self } }
