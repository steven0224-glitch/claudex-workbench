import SwiftUI

@MainActor
struct NativeSettingsView: View {
    @Bindable var state: WorkbenchState
    @State var tab = "general"
    var body: some View {
        TabView(selection: $tab) {
            NativeGeneralSettingsView(state: state).tabItem { Label("일반", systemImage: "gearshape") }.tag("general")
            NativeMaintenanceSettingsView(state: state).tabItem { Label("진단·백업", systemImage: "externaldrive.badge.timemachine") }.tag("maintenance")
            NativeStorageSettingsView(state: state).tabItem { Label("저장 공간", systemImage: "internaldrive") }.tag("storage")
        }.accessibilityIdentifier("settingsTab")
            .frame(minWidth: 620, idealWidth: 760, minHeight: 480, idealHeight: 650)
    }
}

@MainActor
private struct NativeGeneralSettingsView: View {
    @AppStorage("showMenuBarExtra") private var showMenuBarExtra = true
    @Bindable var state: WorkbenchState
    var body: some View {
        Form {
            Section("메뉴 막대") {
                VStack(alignment: .leading, spacing: 8) {
                    Toggle("메뉴 막대에 Workbench 표시", isOn: $showMenuBarExtra)
                        .onChange(of: showMenuBarExtra) { _, visible in Workbench.shared?.item?.isVisible = visible }
                    Text("아이콘을 숨겨도 Dock과 창 메뉴에서 작업실을 열 수 있습니다.").font(.caption).foregroundStyle(.secondary)
                }
            }
            Section("실행") {
                VStack(alignment: .leading, spacing: 8) {
                    NativeCompactField("동시 실행 한도") {
                        Picker("동시 실행 한도", selection: Binding(get: { state.limit }, set: { value in Task { await state.setLimit(value) } })) {
                            ForEach(1...4, id: \.self) { Text("\($0)개").tag($0) }
                        }.pickerStyle(.menu).fixedSize().disabled(state.busy)
                    }
                    Text("같은 프로젝트의 작업은 순서대로 실행합니다.").font(.caption).foregroundStyle(.secondary)
                }
            }
            Section("macOS 알림") {
                VStack(alignment: .leading, spacing: 8) {
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 24) { notificationToggles }.fixedSize(horizontal: true, vertical: false)
                        VStack(alignment: .leading, spacing: 8) { notificationToggles }
                    }
                    if state.nativeStatus["notification_enabled"].isNull { Text("알림 설정 미확인").font(.caption).foregroundStyle(.secondary) }
                    Text("10% 이하였던 한도가 새 관측에서 10%를 넘으면 알립니다. 리셋 예정 시각만으로 알리지 않습니다.").font(.caption).foregroundStyle(.secondary)
                    Text("알림을 켤 때 macOS 권한을 확인합니다. 앱을 종료하면 알림은 멈춥니다.").font(.caption).foregroundStyle(.secondary)
                }
            }
            Section("연결") {
                VStack(alignment: .leading, spacing: 8) {
                    Label(state.connected ? "로컬 작업실에 연결됨" : "작업실에 연결하지 못했습니다", systemImage: state.connected ? "checkmark.circle" : "exclamationmark.triangle")
                    HStack(spacing: 24) {
                        ForEach(["claude", "codex"], id: \.self) { provider in
                            let value = state.providers[provider]
                            NativeCompactField(provider.capitalized) { Text(value.isNull ? "설치 미확인" : value.bool ? "CLI 설치됨" : "CLI 없음").foregroundStyle(.secondary) }
                        }
                    }
                    Text("CLI 존재 여부는 로그인과 실제 모델 사용 가능성을 보장하지 않습니다.").font(.caption).foregroundStyle(.secondary)
                    Button("작업실 다시 열기", systemImage: "arrow.clockwise") { state.onReconnect?() }
                }
            }
            if let connectionError = state.connectionError { Section("연결 확인") { Text(connectionError).foregroundStyle(.secondary).textSelection(.enabled) } }
            if let error = state.error { Section("확인 필요") { Text(error).foregroundStyle(.red).textSelection(.enabled) } }
        }.formStyle(.grouped).toggleStyle(.checkbox).controlSize(.small)
    }
    private var notificationToggles: some View {
        Group {
            Toggle("질문과 작업 종료 알림", isOn: Binding(get: { state.nativeStatus["notification_enabled"].bool }, set: { state.onNotifications?($0) }))
                .disabled(state.nativeStatus["notification_enabled"].isNull)
            Toggle("사용 한도 회복 알림", isOn: Binding(get: { state.quotaRecoveryNotificationsEnabled }, set: { state.onQuotaRecoveryNotifications?($0) }))
        }
    }
}

@MainActor
private struct NativeMaintenanceSettingsView: View {
    @Bindable var state: WorkbenchState
    @State private var backups: [JSONValue] = []
    @State private var diagnostics: JSONValue = .null
    @State private var status = ""
    @State private var loading = false
    @State private var restoreName: String?
    @State private var inspect: JSONValue = .null
    var body: some View {
        Form {
            Section("환경 진단") {
                Text("폴더: " + (state.draft.project.isEmpty ? state.job["project"].string : state.draft.project)).textSelection(.enabled).font(.caption)
                NativeAsyncButton(title: "환경 확인", symbol: "stethoscope") {
                    await state.perform {
                        let path = state.draft.project.isEmpty ? state.job["project"].string : state.draft.project
                        diagnostics = try await state.fetch("/api/diagnostics?project=" + encode(path))
                    }
                }
                ForEach(diagnostics["checks"].array, id: \.self) { check in
                    Label(check["name"].string + ": " + check["detail"].string, systemImage: check["state"].string == "ok" ? "checkmark.circle" : check["state"].string == "error" ? "xmark.circle" : "questionmark.circle")
                        .font(.callout).textSelection(.enabled)
                }
                if !diagnostics["note"].string.isEmpty { Text(diagnostics["note"].string).font(.caption).foregroundStyle(.secondary) }
            }
            Section("작업실 백업") {
                Text("작업이 모두 유휴 상태일 때 실행합니다. 작업 DB·결과·설정과 초안을 보관하며 외부 프로젝트 원본과 로그인 자격 증명은 포함하지 않습니다.").font(.caption).foregroundStyle(.secondary)
                HStack {
                    NativeAsyncButton(title: "전체 백업 만들기", symbol: "externaldrive.badge.plus") {
                        await state.perform {
                            let response = try await state.mutate("/api/backup", body: ["preferences": state.preferences], refreshAfter: false)
                            status = "저장 위치: " + response["path"].string
                            try await reload()
                        }
                    }.disabled(state.busy)
                    NativeAsyncButton(title: "목록 새로고침", symbol: "arrow.clockwise") { await state.perform { try await reload() } }
                }
                if loading { ProgressView("백업 목록 읽는 중…") }
                ForEach(backups, id: \.self) { backup in
                    HStack {
                        VStack(alignment: .leading) { Text(backup["name"].string).textSelection(.enabled); Text(bytes(backup["bytes"].double)).font(.caption).foregroundStyle(.secondary) }
                        Spacer()
                        NativeAsyncButton(title: "내용 확인·복구", symbol: "eye") {
                            await state.perform {
                                inspect = try await state.mutate("/api/backup/inspect", body: ["name": backup["name"]], refreshAfter: false)
                                restoreName = backup["name"].string
                            }
                        }.disabled(state.busy)
                    }
                }
                if !loading && backups.isEmpty { Text("아직 백업이 없습니다.").foregroundStyle(.secondary) }
                if !status.isEmpty { Text(status).font(.caption).textSelection(.enabled) }
            }
            if let connectionError = state.connectionError { Section("연결 확인") { Text(connectionError).foregroundStyle(.secondary).textSelection(.enabled) } }
            if let error = state.error { Section("확인 필요") { Text(error).foregroundStyle(.red).textSelection(.enabled) } }
        }.formStyle(.grouped)
            .task { await state.perform { try await reload() } }
            .alert("백업으로 작업실을 복구할까요?", isPresented: Binding(get: { restoreName != nil }, set: { if !$0 { restoreName = nil } })) {
                Button("복구") {
                    guard let name = restoreName else { return }; restoreName = nil
                    Task { await state.restoreBackup(name); await state.perform { try await reload() } }
                }
                Button("취소", role: .cancel) { restoreName = nil }
            } message: {
                Text("작업 \(inspect["jobs"].int)개 · 파일 \(inspect["files"].int)개 · " + Date(timeIntervalSince1970: inspect["created"].double).formatted() + "\n현재 상태는 별도 백업하고 미처리 질문은 만료됩니다. 외부 프로젝트 원본은 바꾸지 않습니다.")
            }
    }
    private func reload() async throws {
        loading = true; defer { loading = false }
        let response = try await state.fetch("/api/maintenance"); backups = response["backups"].array
    }
    private func encode(_ value: String) -> String { value.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed.subtracting(CharacterSet(charactersIn: "&+=?#"))) ?? "" }
    private func bytes(_ value: Double) -> String { ByteCountFormatter.string(fromByteCount: Int64(value), countStyle: .file) }
}

@MainActor
private struct NativeStorageSettingsView: View {
    @Bindable var state: WorkbenchState
    @State private var storage: JSONValue = .null
    @State private var selected = Set<String>()
    @State private var plan: JSONValue = .null
    @State private var status = ""
    @State private var loading = false
    @State private var confirmCleanup = false
    @State private var generation = 0
    var body: some View {
        Form {
            Section("로컬 저장 공간") {
                if storage.isNull { Text("저장 공간 미확인").foregroundStyle(.secondary) }
                else {
                    LabeledContent("전체", value: bytes(storage["bytes"].double))
                    LabeledContent("백업", value: bytes(storage["backups"].double))
                    if storage["busy"].bool { Text("진행·대기 작업이 끝난 뒤 정리할 수 있습니다.").font(.caption).foregroundStyle(.secondary) }
                    Text(storage["preserved"].string).font(.caption).foregroundStyle(.secondary)
                }
                NativeAsyncButton(title: "저장 공간 새로고침", symbol: "arrow.clockwise") { await state.perform { try await reload() } }
                if loading { ProgressView() }
                DisclosureGroup("작업별 사용량") {
                    ForEach(storage["jobs"].array, id: \.self) { job in
                        VStack(alignment: .leading) {
                            Text(job["title"].string)
                            Text("전체 " + bytes(job["bytes"].double) + " · 산출물 " + bytes(job["artifacts"].double) + " · 오류 로그 " + bytes(job["logs"].double)).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            Section("정리 대상") {
                ForEach(storage["candidates"].array, id: \.self) { candidate in
                    Toggle(candidate["label"].string + " · " + bytes(candidate["bytes"].double), isOn: Binding(get: { selected.contains(candidate["id"].string) }, set: { value in
                        if value { selected.insert(candidate["id"].string) } else { selected.remove(candidate["id"].string) }
                        generation += 1; plan = .null
                    })).disabled(storage["busy"].bool || loading || state.busy)
                }
                if !storage.isNull && storage["candidates"].array.isEmpty { Text("정리할 오래된 로그·백업이 없습니다.").foregroundStyle(.secondary) }
                NativeAsyncButton(title: "선택 항목 미리보기", symbol: "eye") {
                    let version = generation
                    let ids: JSONValue = .array(selected.sorted().map(JSONValue.string))
                    await state.perform {
                        let response = try await state.mutate("/api/storage/preview", body: ["selected": ids], refreshAfter: false)
                        guard version == generation else { return }; plan = response
                    }
                }.disabled(selected.isEmpty || storage["busy"].bool || loading || state.busy)
                if !plan.isNull {
                    Text("휴지통으로 이동할 \(plan["files"].array.count)개 항목 · " + bytes(plan["bytes"].double)).font(.headline)
                    ForEach(plan["files"].array, id: \.self) { file in Text(file["path"].string + " · " + bytes(file["bytes"].double)).font(.caption).textSelection(.enabled) }
                    Text(plan["preserved"].string).font(.caption).foregroundStyle(.secondary)
                    Button("선택 항목을 휴지통으로 이동", role: .destructive) { confirmCleanup = true }.disabled(state.busy)
                }
                if !status.isEmpty { Text(status).font(.caption).textSelection(.enabled) }
            }
            if let connectionError = state.connectionError { Section("연결 확인") { Text(connectionError).foregroundStyle(.secondary).textSelection(.enabled) } }
            if let error = state.error { Section("확인 필요") { Text(error).foregroundStyle(.red).textSelection(.enabled) } }
        }.formStyle(.grouped)
            .task { await state.perform { try await reload() } }
            .alert("확인한 항목을 Mac 휴지통으로 이동할까요?", isPresented: $confirmCleanup) {
                Button("휴지통으로 이동", role: .destructive) {
                    let preview = plan
                    Task {
                        await state.perform {
                            let response = try await state.mutate("/api/storage/cleanup", body: ["selected": preview["selected"], "fingerprint": preview["fingerprint"]], refreshAfter: false)
                            status = "\(response["moved"].int)개 항목을 휴지통으로 이동했습니다." + (response["error"].string.isEmpty ? "" : " " + response["error"].string)
                            try await reload()
                        }
                        if state.error != nil { plan = .null; await state.perform { try await reload() } }
                    }
                }
                Button("취소", role: .cancel) {}
            } message: { Text("\(plan["files"].array.count)개 항목 · " + bytes(plan["bytes"].double) + "\n필요하면 Finder 휴지통에서 되돌릴 수 있습니다.") }
    }
    private func reload() async throws {
        generation += 1; plan = .null; selected = []; loading = true; defer { loading = false }
        storage = try await state.fetch("/api/storage")
    }
    private func bytes(_ value: Double) -> String { ByteCountFormatter.string(fromByteCount: Int64(value), countStyle: .file) }
}
