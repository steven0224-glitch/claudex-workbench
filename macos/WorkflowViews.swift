import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct NativeWorkflowView: View {
    @Bindable var state: WorkbenchState
    @State private var followupPurpose: String?
    @State private var scienceOpen = false
    @State private var comparison: JSONValue = .null
    @State private var comparisonOpen = false
    @State private var changes: JSONValue = .null
    @State private var evidence: JSONValue = .null
    private var jobID: String { state.job["id"].string }
    private var terminal: Bool { ["completed","failed","blocked","interrupted"].contains(state.job["status"].string) }
    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            switch state.selectedTab {
            case "review": reviewContent
            case "changes": changesContent
            default: linkedContent
            }
        }
        .frame(maxWidth:.infinity,alignment:.leading)
        .sheet(isPresented:Binding(get:{ followupPurpose != nil },set:{ if !$0 { followupPurpose = nil } })) {
            WFFollowupView(state:state,jobID:jobID,purpose:followupPurpose ?? "supplement")
        }
        .sheet(isPresented:$scienceOpen) { WFScienceView(state:state,jobID:jobID) }
        .sheet(isPresented:$comparisonOpen) { WFComparisonView(state:state,value:comparison) }
    }
    private var linkedContent: some View {
        DisclosureGroup("후속 작업 · 수정 / 보완 검토 / 재검수") {
            VStack(alignment:.leading,spacing:12) {
                if !state.workflow["parent"].string.isEmpty {
                    HStack {
                        Button("이전 작업으로") { Task { await state.selectJob(state.workflow["parent"].string) } }
                        Button("이전 결과와 비교") { compare(state.workflow["parent"].string) }
                    }
                }
                ForEach(state.workflow["children"].array,id:\.wfID) { child in
                    HStack {
                        Button(child["title"].string + " · " + child["status"].string) { Task { await state.selectJob(child["id"].string) } }
                        Button("결과 비교") { compare(child["id"].string) }
                    }
                }
                ViewThatFits(in:.horizontal) {
                    HStack { followupButtons }
                    VStack(alignment:.leading) { followupButtons }
                }
                Button("Claude Science 연결") { scienceOpen = true }
                if !terminal { Text("원 작업이 종료된 뒤 후속 작업을 시작할 수 있습니다.").font(.caption).foregroundStyle(.secondary) }
                Text("후속 작업의 완료가 원 검토의 승인을 뜻하지 않습니다. 각 판정과 확인 범위를 따로 보존합니다.").font(.caption).foregroundStyle(.secondary)
            }.padding(.top,8)
        }
    }
    @ViewBuilder private var followupButtons: some View {
        Button("수용한 지적 반영") { followupPurpose = "fix" }.disabled(!terminal)
        Button("보완 검토") { followupPurpose = "supplement" }.disabled(!terminal)
        Button("독립 재검수") { followupPurpose = "recheck" }.disabled(!terminal)
    }
    private func compare(_ other: String) {
        let id = jobID
        Task { await state.perform {
            let value = try await state.fetch("/api/jobs/\(id)/compare?other=" + WorkbenchState.query(other))
            guard state.selectedID == id else { return }; comparison = value; comparisonOpen = true
        } }
    }
    private var reviewContent: some View {
        VStack(alignment:.leading,spacing:16) {
            Text("지적별 처리").font(.headline)
            if state.workflow["findings"].array.isEmpty { Text("구조화된 검토 지적이 아직 없습니다.").foregroundStyle(.secondary) }
            ForEach(state.workflow["findings"].array,id:\.wfKey) { row in
                WFFindingView(state:state,jobID:jobID,row:row).id(jobID + row["key"].string)
            }
            Divider()
            Text("검토 기록").font(.headline)
            if state.events.filter({ $0["kind"].string == "review" }).isEmpty { Text("불러온 기록에 독립 검토가 없습니다.").foregroundStyle(.secondary) }
            ForEach(state.events.filter { $0["kind"].string == "review" },id:\.self) { event in
                WFSearchDisclosure(title:event["actor"].string + " · " + event["review"]["verdict"].string + " · " + WFDate(event["at"].double), text:event["review"].pretty, query:state.searchQuery) {
                    WFReviewBody(value:event["review"],query:state.searchQuery)
                }
            }
            if state.detail["has_older"].bool { Button("이전 기록 더 불러오기") { Task { await state.loadOlder() } } }
            Text("지적별 처리에는 전체 저장 검토를 반영합니다. 아래 검토 기록은 불러온 대화 범위입니다.").font(.caption).foregroundStyle(.secondary)
        }
    }
    private var changesContent: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Button("변경·백업 확인") { load("changes") }
                Button("현재 근거 버전 확인") { load("evidence") }
            }
            if !changes.isNull {
                Text(changes["attribution"].string).foregroundStyle(.secondary).textSelection(.enabled)
                ForEach(changes["files"].array,id:\.wfPath) { file in
                    WFChangeView(state:state,jobID:jobID,file:file,onRestored:{ evidence = .null; load("changes") })
                }
                if changes["files"].array.isEmpty { Text("기록된 변경이 없습니다. 실행 전·중단 작업은 사본이 아직 없을 수 있습니다.").foregroundStyle(.secondary) }
                WFDetails(title:"백업·관찰 범위의 한계",value:changes["limitations"])
            }
            if !evidence.isNull {
                Text(evidence["stale"].bool ? "근거 파일이 변경되었거나 접근할 수 없습니다. 이전 판정을 현재 자료에 적용하지 마세요." : "기준 파일의 현재 해시를 확인했습니다. 완독·전체 근거 확보를 뜻하지 않습니다.")
                    .foregroundStyle(evidence["stale"].bool ? Color.orange : Color.secondary)
                Text(evidence["note"].string).font(.caption).foregroundStyle(.secondary)
                ForEach(["changed","unreadable","unchanged"],id:\.self) { status in
                    let files = evidence["files"].array.filter { $0["status"].string == status }
                    DisclosureGroup((status == "changed" ? "변경됨" : status == "unreadable" ? "접근 불가" : "버전 일치") + " \(files.count)개") {
                        ForEach(files,id:\.self) { file in WFDetails(title:file["path"].string,value:file) }
                    }
                }
                WFDetails(title:"접근 점검 기록 · 부분 읽기와 실패",value:evidence["preflight"])
                WFDetails(title:"기준에서 제외된 범위",value:evidence["limitations"])
            }
        }
    }
    private func load(_ kind: String) {
        let id = jobID
        Task { await state.perform {
            let value = try await state.fetch("/api/jobs/\(id)/\(kind)")
            guard state.selectedID == id else { return }
            if kind == "changes" { changes = value } else { evidence = value }
        } }
    }
}

private struct WFFindingView: View {
    @Bindable var state: WorkbenchState
    let jobID: String, row: JSONValue
    @State private var decision = "pending"
    @State private var reason = ""
    @State private var loaded = false
    @State private var saved = false
    private var key: String { row["key"].string }
    private var finding: JSONValue { row["finding"] }
    var body: some View {
        WFSearchDisclosure(title:"\(row["review_id"].int) · \(finding["id"].string) · \(finding["severity"].string) · \(finding["path"].string.isEmpty ? finding["title"].string : finding["path"].string)", text:finding.pretty, query:state.searchQuery) {
            VStack(alignment:.leading,spacing:10) {
                Text("저장된 처리 · " + (["pending":"미처리", "accept":"수용", "reject":"기각", "defer":"보류"][row["decision"].string] ?? (row["decision"].string.isEmpty ? "미처리" : row["decision"].string)))
                    .font(.caption.weight(.medium)).padding(.horizontal, 8).padding(.vertical, 3)
                    .background(.quaternary, in: Capsule()).overlay(Capsule().strokeBorder(Color(nsColor: .separatorColor)))
                Text(WFHighlighted(finding["evidence"].string.isEmpty ? finding["message"].string : finding["evidence"].string, query:state.searchQuery)).textSelection(.enabled)
                Text(WFHighlighted(finding["fix"].string.isEmpty ? finding["suggested_fix"].string : finding["fix"].string, query:state.searchQuery)).textSelection(.enabled)
                Picker("지적 처분",selection:$decision) {
                    Text("미처리").tag("pending"); Text("수용").tag("accept"); Text("기각").tag("reject"); Text("보류").tag("defer")
                }.frame(maxWidth:260)
                Text("처분 근거").font(.caption)
                TextEditor(text:$reason).frame(minHeight:60,maxHeight:120).overlay(RoundedRectangle(cornerRadius:4).stroke(.quaternary))
                HStack {
                    Button("처분 저장") { save() }.disabled(state.busy || reason.count > 4000 || (["reject","defer"].contains(decision) && reason.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty))
                    if saved { Text("저장했습니다.").foregroundStyle(.secondary) }
                }
                ForEach(state.workflow["children"].array.filter { $0["accepted_findings"].array.contains(.string(key)) },id:\.self) { child in
                    Button("연결된 수정 · " + child["title"].string) { Task { await state.selectJob(child["id"].string) } }
                }
                Text("수용은 수정 완료·검수 통과 표시가 아닙니다. 연결된 작업의 결과·변경·판정을 확인하세요.").font(.caption).foregroundStyle(.secondary)
            }.padding(.vertical,8)
        }
        .onAppear {
            guard !loaded else { return }; loaded = true
            let d = state.answerDrafts["finding:" + key]
            decision = d["decision"].string.isEmpty ? row["decision"].string : d["decision"].string
            reason = d.isNull ? row["reason"].string : d["reason"].string
        }
        .onChange(of:decision) { _,_ in cache() }.onChange(of:reason) { _,_ in cache() }
    }
    private func cache() { guard loaded else { return }; saved = false; state.saveLocalDraft("finding:" + key,value:["decision":.string(decision),"reason":.string(reason)]) }
    private func save() {
        Task { await state.perform {
            _ = try await state.mutate("/api/jobs/\(jobID)/decision",body:["key":.string(key),"decision":.string(decision),"reason":.string(reason)])
            state.saveLocalDraft("finding:" + key,value:.null); saved = true
        } }
    }
}

@MainActor
struct NativeConversationComposer: View {
    @Bindable var state: WorkbenchState
    @State private var text = ""
    @State private var purpose = "supplement"
    @State private var followupOpen = false
    @State private var loaded = false
    @FocusState private var focused: Bool
    private var jobID: String { state.selectedID ?? "" }
    private var status: String { state.job["status"].string }
    private var limit: Int { WFComposerLimit(status) }
    private var active: Bool { limit == 4000 }
    private var draftKey: String { jobID + ":" + purpose }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if limit > 0 {
                VStack(alignment: .leading, spacing: 8) {
                    TextField(active ? "다음 단계에 전달할 내용" : "이 결과를 바탕으로 요청할 내용", text: $text, axis: .vertical)
                        .lineLimit(1...5).textFieldStyle(.plain).focused($focused).padding(.vertical, 4)
                        .accessibilityLabel(active ? "추가 지시" : "후속 요청").accessibilityIdentifier("conversationComposer")
                    HStack(spacing: 10) {
                        if active {
                            Label("추가 지시", systemImage: "arrow.turn.up.right").font(.caption).foregroundStyle(.secondary)
                        } else {
                            Picker("후속 요청 방식", selection: $purpose) {
                                Text("보완 검토").tag("supplement")
                                Text("수용한 지적 반영").tag("fix")
                                Text("독립 재검수").tag("recheck")
                            }.labelsHidden().controlSize(.small).fixedSize().accessibilityIdentifier("followupPurpose")
                        }
                        Spacer(minLength: 0)
                        Text("\(text.count) / \(limit)").font(.caption2).monospacedDigit()
                            .foregroundStyle(text.count > limit ? Color.red : Color.secondary)
                            .accessibilityLabel("\(limit)자 중 \(text.count)자 입력")
                        NativeAsyncButton(title: active ? "다음 단계에 전달" : "후속 작업 설정", symbol: "arrow.up") { await submit() }
                            .controlSize(.small).buttonStyle(.borderedProminent).fixedSize()
                            .disabled(!state.connected || state.busy || !WFComposerCanSubmit(text, status: status)).accessibilityIdentifier("conversationSend")
                    }
                }
                .padding(12)
                .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 16))
                .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(focused ? Color.accentColor : Color(nsColor: .separatorColor), lineWidth: focused ? 1.5 : 1))
                Text(active ? "단계가 끝난 뒤 전달됩니다." : "범위와 자료를 확인한 뒤 새 작업으로 시작합니다.")
                    .font(.caption2).foregroundStyle(.secondary).padding(.horizontal, 4)
            } else if status == "stopping" {
                Label("중단을 처리하고 있습니다.", systemImage: "stop.circle").font(.callout).foregroundStyle(.secondary)
            }
        }
        .onAppear { loadDraft() }
        .onChange(of: active) { _, _ in loadDraft() }
        .onChange(of: purpose) { _, _ in loadDraft() }
        .onChange(of: followupOpen) { _, open in if !open { loadDraft() } }
        .onChange(of: text) { _, _ in cacheDraft() }
        .onReceive(NotificationCenter.default.publisher(for: Notification.Name("ClaudexSubmitRequest"))) { _ in
            guard focused, !followupOpen, !state.showComposer else { return }
            Task { await submit() }
        }
        .sheet(isPresented: $followupOpen) { WFFollowupView(state: state, jobID: jobID, purpose: purpose) }
    }
    private func loadDraft() {
        loaded = false
        text = active ? state.instructionDrafts[jobID].string : state.followupDrafts[draftKey]?["request"].string ?? ""
        loaded = true
    }
    private func cacheDraft() {
        guard loaded, !jobID.isEmpty else { return }
        if active { state.saveInstructionDraft(jobID, text: text) }
        else if limit > 0 {
            var draft = state.followupDrafts[draftKey]?.object ?? [:]
            draft["request"] = .string(text)
            state.followupDrafts[draftKey] = .object(draft)
        }
    }
    private func submit() async {
        guard nativeCanSubmit(), state.connected, !state.busy, !jobID.isEmpty, WFComposerCanSubmit(text, status: status) else { return }
        if !active { cacheDraft(); followupOpen = true; return }
        let id = jobID, submitted = text
        await state.perform {
            _ = try await state.mutate("/api/jobs/\(id)/instruction", body: ["text": .string(submitted)])
            if state.instructionDrafts[id].string == submitted { state.saveInstructionDraft(id, text: "") }
            if state.selectedID == id && active && text == submitted { text = "" }
        }
    }
}

private func WFComposerLimit(_ status: String) -> Int {
    if ["queued", "running", "waiting"].contains(status) { return 4000 }
    if ["completed", "failed", "blocked", "interrupted"].contains(status) { return 8000 }
    return 0
}
private func WFComposerCanSubmit(_ text: String, status: String) -> Bool {
    let limit = WFComposerLimit(status)
    return limit > 0 && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && text.count <= limit
}

struct WFFollowupView: View {
    @Bindable var state: WorkbenchState
    let jobID: String, purpose: String
    @Environment(\.dismiss) private var dismiss
    @State private var request = ""
    @State private var required = ""
    @State private var allowEdit = false
    @State private var message = ""
    @State private var loaded = false
    @State private var submitting = false
    @FocusState private var focusedField: String?
    private var draftKey: String { jobID + ":" + purpose }
    private var accepted: [JSONValue] { state.workflow["findings"].array.filter { $0["decision"].string == "accept" } }
    private var draft: JSONValue { ["request": .string(request), "required_files": .string(required)] }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(purpose == "fix" ? "수용한 지적 반영" : purpose == "recheck" ? "독립 재검수" : "보완 검토")
                .font(.title2).padding(24)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Text("대상 폴더: " + state.job["project"].string).textSelection(.enabled)
                    if purpose == "fix" {
                        Text("저장된 수용 지적 \(accepted.count)개만 반영합니다. 새 작업에서 현재 파일을 확인하고 독립 최종 검토를 수행합니다.")
                        VStack(alignment: .leading) {
                            ForEach(accepted, id: \.self) { row in Text(row["finding"]["id"].string + " · " + row["finding"]["path"].string + " · " + row["finding"]["fix"].string) }
                        }
                        Toggle("위 범위의 원본 편집 허용", isOn: $allowEdit).accessibilityIdentifier("followupAllowEdit")
                    } else { Text("원본 편집 없이 현재 자료와 이전 결과를 읽습니다.").foregroundStyle(.secondary) }
                    Text("추가 요청 (8,000자 이내)")
                    TextEditor(text: $request).frame(height: 100).border(.quaternary).focused($focusedField, equals: "request")
                        .accessibilityLabel("후속 요청").accessibilityIdentifier("followupRequest")
                    Text("필수 근거 파일 · 한 줄에 절대 경로 하나")
                    TextEditor(text: $required).frame(height: 80).border(.quaternary).focused($focusedField, equals: "files")
                        .accessibilityLabel("후속 요청의 근거 파일").accessibilityIdentifier("followupFiles")
                        .onDrop(of: [UTType.fileURL], isTargeted: nil) { receiveFiles($0) }
                    Button("파일 선택") { state.onPickFiles?(false) { paths in required = WFRequiredPaths(existing: required, paths: paths) } }
                    if !message.isEmpty { Text(message).foregroundStyle(.red) }
                }.frame(maxWidth: .infinity, alignment: .leading).padding(24)
            }.frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            Divider()
            HStack {
                Button("취소") { dismiss() }.keyboardShortcut(.cancelAction).disabled(submitting)
                Spacer()
                Button("후속 작업 시작") { submit() }.disabled(!state.connected || state.busy || submitting || request.count > 8000 || (purpose == "fix" && (!allowEdit || accepted.isEmpty)))
                    .accessibilityIdentifier("followupSubmit")
            }.padding(24)
        }.frame(minWidth: 560, idealWidth: 640, maxWidth: .infinity, minHeight: 480, idealHeight: 560, maxHeight: .infinity)
        .onAppear {
            guard !loaded else { return }
            let saved = state.followupDrafts[draftKey]
            request = saved?["request"].string ?? ""
            let files = saved?["required_files"] ?? .null
            required = files.isNull ? state.job["required_files"].array.map(\.string).joined(separator:"\n") : files.string
            loaded = true; cacheDraft()
        }
        .onChange(of: request) { _, _ in cacheDraft() }
        .onChange(of: required) { _, _ in cacheDraft() }
        .onReceive(NotificationCenter.default.publisher(for:Notification.Name("ClaudexSubmitRequest"))) { _ in
            guard focusedField != nil, !state.showComposer else { return }; submit()
        }
    }
    private func cacheDraft() { if loaded { state.followupDrafts[draftKey] = draft } }
    private func receiveFiles(_ providers: [NSItemProvider]) -> Bool {
        guard !providers.isEmpty else { return false }
        for provider in providers.prefix(100) {
            provider.loadObject(ofClass:NSURL.self) { value,_ in
                guard let url = value as? URL, url.isFileURL else { return }
                let path = url.path
                Task { @MainActor in required = WFRequiredPaths(existing:required,paths:[path]) }
            }
        }
        return true
    }
    private func submit() {
        guard nativeCanSubmit(), state.connected, !state.busy, !submitting, request.count <= 8000,
              purpose != "fix" || (allowEdit && !accepted.isEmpty) else { return }
        submitting = true
        let submitted = draft
        let body: JSONValue = ["purpose":.string(purpose),"request":.string(request),"allow_edit":.bool(purpose == "fix" && allowEdit),"required_files":.array(required.split(whereSeparator:\.isNewline).map { .string($0.trimmingCharacters(in:.whitespaces)) }.filter { !$0.string.isEmpty })]
        Task {
            defer { submitting = false }
            do {
                let child = try await state.mutate("/api/jobs/\(jobID)/followup",body:body,refreshAfter:false)
                if state.followupDrafts[draftKey] == submitted { state.followupDrafts.removeValue(forKey: draftKey) }
                dismiss(); await state.selectJob(child["id"].string); await state.refresh()
            } catch { message = error.localizedDescription }
        }
    }
}

private struct WFChangeView: View {
    @Bindable var state: WorkbenchState
    let jobID: String, file: JSONValue
    let onRestored: () -> Void
    @State private var expanded = false
    @State private var value: JSONValue = .null
    @State private var confirmRestore = false
    @State private var loading = false
    @State private var message = ""
    var body: some View {
        DisclosureGroup(file["path"].string + (file["backup"].bool ? " · 이전 텍스트 백업 있음" : " · 이전 백업 없음"),isExpanded:$expanded) {
            VStack(alignment:.leading,spacing:10) {
                if loading { ProgressView() }
                if !message.isEmpty { Text(message).foregroundStyle(.red) }
                Text(value["diff"].string).font(.system(.caption,design:.monospaced)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                if value["truncated"].bool { Text("비교가 길어 일부만 표시합니다.").foregroundStyle(.secondary) }
                if value["conflict"].bool { Text("작업 이후 변경되어 자동 복원할 수 없습니다.").foregroundStyle(.orange) }
                if value["restorable"].bool { Button("이 파일을 이전 백업으로 복원") { confirmRestore = true }.disabled(state.busy) }
            }.padding(.vertical,8)
        }
        .onChange(of:expanded) { _,open in if open && value.isNull { Task { await load() } } }
        .alert("이전 백업으로 복원할까요?",isPresented:$confirmRestore) {
            Button("취소",role:.cancel) {}
            Button("복원") { Task {
                do { _ = try await state.mutate("/api/jobs/\(jobID)/restore",body:["path":file["path"],"expected":value["expected"]]); await load(); onRestored() }
                catch { message = error.localizedDescription }
            } }
        } message: { Text(file["path"].string + "\n표시된 작업 후 버전과 현재 파일이 같을 때만 복원합니다. 현재 내용도 별도 보관하며 이전 검토 판정은 무효화됩니다.") }
    }
    private func load() async {
        loading = true; defer { loading = false }
        do { value = try await state.fetch("/api/jobs/\(jobID)/changes?path=" + WorkbenchState.query(file["path"].string)); message = "" }
        catch { message = error.localizedDescription }
    }
}

struct WFComparisonView: View {
    @Bindable var state: WorkbenchState
    let value: JSONValue
    @Environment(\.dismiss) private var dismiss
    @State private var mode = "parallel"
    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack { Text("수정 전후 결과 비교").font(.title2); Spacer(); Button("닫기") { dismiss() }.keyboardShortcut(.cancelAction) }
            Text(value["note"].string).foregroundStyle(.secondary)
            Picker("비교 내용",selection:$mode) { Text("나란히 보기").tag("parallel"); Text("변경 부분").tag("diff"); Text("검토 지적").tag("review") }.pickerStyle(.segmented)
            if mode == "diff" {
                ScrollView([.horizontal,.vertical]) { Text(value["diff"].string.isEmpty ? "표시 범위에서 결과 본문의 차이가 없습니다." : value["diff"].string).font(.system(.body,design:.monospaced)).textSelection(.enabled).padding() }
            } else {
                HStack(alignment:.top,spacing:18) {
                    ForEach(["before","after"],id:\.self) { key in
                        let item = value[key]
                        ScrollView {
                            VStack(alignment:.leading,spacing:10) {
                                Text((key == "before" ? "이전 · " : "후속 · ") + item["title"].string).font(.headline)
                                if mode == "review" { WFReviewBody(value:item["review"]) }
                                else {
                                    Button("전체 문서로 보기") { dismiss(); Task { await state.selectJob(item["id"].string); state.selectedTab = "result"; state.showDocument(["kind":"markdown","text":item["result"],"job":item["id"]]) } }
                                    Text(item["result"].string.isEmpty ? "아직 결과가 없습니다." : item["result"].string).textSelection(.enabled)
                                }
                            }.frame(maxWidth:.infinity,alignment:.leading)
                        }.frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                    }
                }
            }
            if value["truncated"].bool { Text("긴 결과는 일부만 비교합니다. 전체 내용은 각 작업에서 확인하세요.").font(.caption).foregroundStyle(.secondary) }
        }.padding(24).frame(minWidth: 560, idealWidth: 820, maxWidth: .infinity, minHeight: 480, idealHeight: 560, maxHeight: .infinity)
    }
}

struct WFScienceView: View {
    @Bindable var state: WorkbenchState
    let jobID: String
    @Environment(\.dismiss) private var dismiss
    @State private var request = ""
    @State private var status = ""
    @State private var setup: JSONValue = .null
    @State private var error = ""
    private var terminal: Bool { ["completed","blocked","failed","interrupted"].contains(state.job["status"].string) }
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack { Text("Claude Science 연결").font(.title2); Spacer(); Button("닫기") { dismiss() }.keyboardShortcut(.cancelAction) }
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    Text("MCP 커넥터는 요청 읽기·결과 반환을 연결합니다. Science에서 작업 시작은 직접 요청하세요. 복사·붙여넣기도 사용할 수 있습니다.").foregroundStyle(.secondary)
                    Button("MCP 연결 설정 보기") { Task { do { setup = try await state.mutate("/api/science-mcp/setup",refreshAfter:false) } catch { self.error = error.localizedDescription } } }
                    if !setup.isNull {
                        Text("Science 설정 → Connectors → Add connector → Local command. 환경변수에는 제한된 전달용 키가 포함됩니다. 외부에 공유하지 마세요.").font(.caption)
                        ForEach(["name","command","args","env"],id:\.self) { key in
                            let text = key == "name" || key == "command" ? setup[key].string : setup[key].pretty
                            DisclosureGroup(key) { VStack(alignment:.leading) { Text(text).font(.system(.caption,design:.monospaced)).textSelection(.enabled); Button(key + " 복사") { WFCopy(text) } } }
                        }
                        Text("Science 샌드박스의 프로그램·파일·로컬 연결 권한 요청은 직접 확인하세요.").font(.caption).foregroundStyle(.secondary)
                    }
                    Text("Science 추가 분석 요청 (8,000자 이내)")
                    TextEditor(text:$request).frame(height:90).border(.quaternary)
                    if !status.isEmpty { Text(status).foregroundStyle(.secondary) }
                    if !error.isEmpty { Text(error).foregroundStyle(.red) }
                    ForEach(state.job["science_handoffs"].array,id:\.wfID) { handoff in
                        WFScienceHandoffView(state:state,jobID:jobID,item:handoff,onSelect:{ dismiss() }).id(handoff["id"].string)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
            }.frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            Divider()
            HStack {
                Button("요청 준비") { action(["action":"prepare","request":.string(request)]) }.disabled(state.busy || !terminal || request.count > 8000)
                Button("이 Mac의 Science 열기") { action(["action":"open"]) }.disabled(state.busy)
                Button("상태 다시 확인") { action(["action":"status"]) }.disabled(state.busy)
                Spacer()
            }
        }.padding(24).frame(minWidth: 560, idealWidth: 700, maxWidth: .infinity, minHeight: 480, idealHeight: 560, maxHeight: .infinity)
        .task { action(["action":"status"]) }
    }
    private func action(_ body: JSONValue) {
        Task { do {
            let result = try await state.mutate("/api/jobs/\(jobID)/science",body:body,refreshAfter:!["status","open"].contains(body["action"].string))
            status = result["message"].string; error = ""
            if body["action"].string == "prepare" { request = "" }
        } catch { self.error = error.localizedDescription } }
    }
}

struct WFScienceHandoffView: View {
    @Bindable var state: WorkbenchState
    let jobID: String, item: JSONValue
    let onSelect: () -> Void
    @State private var autoContinue = true
    @State private var loaded = false
    @State private var returnedText = ""
    @State private var requestText = ""
    @State private var message = ""
    private var title: String { WFDate(item["created"].double) + " · " + (["prepared":"전달 준비","imported":"결과 가져옴 · 검증 전","linked":"후속 작업 연결"][item["status"].string] ?? item["status"].string) }
    var body: some View {
        DisclosureGroup(title) {
            VStack(alignment:.leading,spacing:12) {
                Text(item["mcp_enabled"].bool ? "MCP 전달 허용됨 · " + (item["mcp_read_at"].isNull ? "아직 읽기 기록 없음" : "요청 읽음") : "MCP에 공개되지 않은 요청").font(.caption).foregroundStyle(.secondary)
                if item["result_file"].string.isEmpty {
                    Toggle("결과 반환 후 Claude 종합·Codex 검토 자동 시작",isOn:$autoContinue)
                    Button(item["mcp_enabled"].bool ? "MCP 전달 설정 저장" : "MCP로 전달 허용") { action(["action":"share","enabled":true,"auto_continue":.bool(autoContinue)]) }.disabled(state.busy)
                }
                if item["mcp_enabled"].bool { Button("MCP 전달 해제") { action(["action":"share","enabled":false]) }.disabled(state.busy) }
                Button("Science 시작 문장 복사") { WFCopy("Claudex의 get_request(job_id=\"\(jobID)\", handoff_id=\"\(item["id"].string)\")로 요청을 읽고 분석해줘. 결과·출처·한계는 submit_result로 같은 ID에 반환해줘. 새 문헌이나 권한이 필요하면 먼저 나에게 물어봐.") }
                Button("요청 다시 보기 · 복사") { Task { do { requestText = try await state.fetchText("/api/artifacts/\(jobID)/" + WorkbenchState.query(item["request_file"].string)) } catch { message = error.localizedDescription } } }
                if !requestText.isEmpty { DisclosureGroup("전달 요청 본문") { Text(requestText).textSelection(.enabled); Button("요청 복사") { WFCopy(requestText) } } }
                if item["result_file"].string.isEmpty {
                    Text("Science 결과 본문 · 출처와 계산 내용 포함")
                    TextEditor(text:$returnedText).frame(height:100).border(.quaternary)
                    Button("결과 가져오기") { action(["action":"return","text":.string(returnedText)]) }.disabled(state.busy || returnedText.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || returnedText.count > 100_000)
                } else {
                    Text(item["result_file"].string).textSelection(.enabled)
                    Text("받은 결과는 검증 전입니다. 후속 종합과 독립 검토를 확인하세요.").font(.caption).foregroundStyle(.secondary)
                    Button(item["child_id"].string.isEmpty ? "Claude 종합 · Codex 검토 시작" : "연결된 작업 보기") {
                        if !item["child_id"].string.isEmpty { onSelect(); Task { await state.selectJob(item["child_id"].string) } }
                        else { action(["action":"continue"]) }
                    }.disabled(state.busy)
                }
                if !message.isEmpty { Text(message).foregroundStyle(.red) }
            }.padding(.vertical,10)
        }
        .onAppear { if !loaded { loaded = true; autoContinue = item["auto_continue"].isNull ? true : item["auto_continue"].bool } }
    }
    private func action(_ body: JSONValue) {
        var payload = body; payload["id"] = item["id"]
        Task { do {
            let result = try await state.mutate("/api/jobs/\(jobID)/science",body:payload)
            message = ""
            if body["action"].string == "return" { returnedText = "" }
            if body["action"].string == "continue", !result["child_id"].string.isEmpty { onSelect(); await state.selectJob(result["child_id"].string) }
        } catch { message = error.localizedDescription } }
    }
}

private struct WFReviewBody: View {
    let value: JSONValue
    var query = ""
    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            Text(WFHighlighted(value["verdict"].string,query:query)).font(.headline)
            Text(WFHighlighted(value["summary"].string,query:query)).textSelection(.enabled)
            ForEach(value["findings"].array,id:\.self) { finding in
                WFSearchDisclosure(title:finding["id"].string + " · " + finding["severity"].string + " · " + finding["path"].string, text:finding.pretty, query:query) {
                    Text(WFHighlighted(finding["evidence"].string,query:query)).textSelection(.enabled)
                    Text(WFHighlighted(finding["fix"].string,query:query)).textSelection(.enabled)
                }
            }
            WFDetails(title:"확인한 범위",value:value["coverage"],query:query)
            WFDetails(title:"검토의 한계",value:value["limitations"],query:query)
        }.padding(.vertical,8)
    }
}
private struct WFDetails: View {
    let title: String, value: JSONValue
    var query = ""
    private var text: String { value.string.isEmpty ? value.pretty : value.string }
    var body: some View {
        WFSearchDisclosure(title:title,text:text,query:query) {
            Text(WFHighlighted(text,query:query)).font(.system(.caption,design:.monospaced)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
        }
    }
}

private struct WFSearchDisclosure<Content: View>: View {
    let title: String, text: String, query: String
    @ViewBuilder var content: () -> Content
    @State private var expanded = false
    private var matches: Bool { WFSearchContains(title + "\n" + text, query:query) }
    var body: some View {
        DisclosureGroup(isExpanded:$expanded,content:content) { Text(WFHighlighted(title,query:query)) }
            .onAppear { if matches { expanded = true } }
            .onChange(of:query) { _,_ in if matches { expanded = true } }
            .onChange(of:matches) { _,value in if value { expanded = true } }
    }
}
private func WFSearchContains(_ text: String, query: String) -> Bool {
    let term = query.trimmingCharacters(in:.whitespacesAndNewlines)
    return !term.isEmpty && text.range(of:term,options:.caseInsensitive) != nil
}
private func WFHighlighted(_ text: String, query: String) -> AttributedString {
    let term = query.trimmingCharacters(in:.whitespacesAndNewlines)
    guard !term.isEmpty else { return AttributedString(text) }
    var result = AttributedString()
    var cursor = text.startIndex
    while cursor < text.endIndex, let range = text.range(of:term,options:.caseInsensitive,range:cursor..<text.endIndex) {
        result.append(AttributedString(String(text[cursor..<range.lowerBound])))
        var hit = AttributedString(String(text[range]))
        hit.backgroundColor = .yellow.opacity(0.4)
        hit.foregroundColor = .primary
        result.append(hit)
        cursor = range.upperBound
    }
    result.append(AttributedString(String(text[cursor...])))
    return result
}
private func WFDate(_ value: Double) -> String { Date(timeIntervalSince1970:value).formatted(date:.abbreviated,time:.shortened) }
@MainActor private func WFCopy(_ text: String) { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(text,forType:.string) }

private extension JSONValue {
    var wfID: String { self["id"].string }
    var wfKey: String { self["key"].string }
    var wfPath: String { self["path"].string }
}

private func WFRequiredPaths(existing: String, paths: [String]) -> String {
    var all = existing.split(whereSeparator:\.isNewline).map { $0.trimmingCharacters(in:.whitespaces) }.filter { !$0.isEmpty }
    for path in paths.prefix(100) where !all.contains(path) && all.count < 100 {
        if (try? URL(fileURLWithPath:path).resourceValues(forKeys:[.isRegularFileKey]).isRegularFile) == true { all.append(path) }
    }
    return all.joined(separator:"\n")
}
#if CLAUDEX_CHECKS
func workflowSelfCheck() throws {
    for status in ["queued", "running", "waiting"] {
        precondition(WFComposerCanSubmit(String(repeating: "가", count: 4000), status: status))
        precondition(!WFComposerCanSubmit(String(repeating: "가", count: 4001), status: status))
    }
    for status in ["completed", "failed", "blocked", "interrupted"] {
        precondition(WFComposerCanSubmit(String(repeating: "가", count: 8000), status: status))
        precondition(!WFComposerCanSubmit(String(repeating: "가", count: 8001), status: status))
    }
    precondition(!WFComposerCanSubmit("요청", status: "stopping"))
    precondition(!WFComposerCanSubmit("요청", status: "unknown"))
    precondition(!WFComposerCanSubmit(" \n", status: "running"))
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("claudex-followup-check-" + UUID().uuidString)
    try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
    defer { try? FileManager.default.removeItem(at:folder) }
    let file = folder.appendingPathComponent("synthetic.txt"); try Data("fixture".utf8).write(to:file)
    precondition(WFRequiredPaths(existing:"",paths:[folder.path,file.path,file.path]) == file.path)
    let full = (0..<100).map { "/tmp/existing-\($0)" }.joined(separator:"\n")
    precondition(WFRequiredPaths(existing:full,paths:[file.path]) == full)
    let source = "검토 AbC · abc · 🧪 근거"
    let highlighted = WFHighlighted(source,query:" abc ")
    precondition(String(highlighted.characters) == source)
    precondition(highlighted.runs.filter { $0.backgroundColor != nil }.count == 2)
    precondition(WFSearchContains("🧪 근거",query:"근거"))
    precondition(!WFSearchContains(source,query:"  "))
    precondition(WFHighlighted(source,query:"").runs.allSatisfy { $0.backgroundColor == nil })
    print("Native followup file filtering and review search Unicode/case/blank-query checks passed")
}
#endif
