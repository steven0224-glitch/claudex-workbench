import SwiftUI
import WebKit
import UniformTypeIdentifiers

/// Only this trusted, fixed document page receives the bridge. Generated HTML lives in a scriptless sandbox.
struct NativeDocumentView:NSViewRepresentable {
    let state:WorkbenchState
    func makeCoordinator()->Coordinator {Coordinator(state:state)}
    func makeNSView(context:Context)->WKWebView {
        let config=WKWebViewConfiguration()
        config.userContentController.add(context.coordinator,name:"document")
        let view=WKWebView(frame:.zero,configuration:config);view.navigationDelegate=context.coordinator
        view.setValue(false,forKey:"drawsBackground");context.coordinator.view=view
        Workbench.shared?.webView=view
        if CommandLine.arguments.contains("--window-check") { print("Document created; platform registered: \(Workbench.shared != nil)") }
        view.load(URLRequest(url:state.baseURL.appendingPathComponent("native-document.html")))
        return view
    }
    func updateNSView(_ view:WKWebView,context:Context) {Workbench.shared?.webView=view;context.coordinator.update(state.documentRequest)}
    static func dismantleNSView(_ view:WKWebView,coordinator:Coordinator){coordinator.retryTask?.cancel();view.configuration.userContentController.removeScriptMessageHandler(forName:"document");view.stopLoading()}
    @MainActor final class Coordinator:NSObject,WKNavigationDelegate,WKScriptMessageHandler {
        let state:WorkbenchState
        weak var view:WKWebView?
        var ready=false;var request:JSONValue = .null;var generation=0;var retries=0;var retryTask:Task<Void,Never>?
        init(state:WorkbenchState){self.state=state}
        func trusted(_ frame:WKFrameInfo)->Bool {
            let origin=frame.securityOrigin,base=state.baseURL
            return frame.isMainFrame && origin.protocol==base.scheme && origin.host==base.host && origin.port==base.port && frame.request.url?.path=="/native-document.html"
        }
        func update(_ value:JSONValue) {
            guard ready,value != request else{return};request=value;generation += 1
            if value["kind"].string=="artifact",let platform=Workbench.shared {
                let endpoint=value["endpoint"].string,name=value["name"].string,current=generation
                guard platform.validPreviewEndpoint(endpoint) else {state.error="잘못된 문서 요청입니다.";return}
                platform.request(endpoint){[weak self] data,error in
                    guard let self,current==self.generation else{return}
                    guard let data,error==nil,data.count<=50*1024*1024 else {self.state.error=error?.localizedDescription ?? "문서 용량 제한(50 MB)을 초과했습니다.";return}
                    let ext=(name as NSString).pathExtension.lowercased()
                    var document=value.object
                    if value["raw"].bool,let text=String(data:data,encoding:.utf8) {
                        document["text"] = .string(String(text.prefix(200000)));document["truncated"] = .bool(text.count>200000);document["kind"]="text"
                    }else if ["pdf","png","jpg","jpeg","gif","webp","html","htm"].contains(ext) {
                        document["base64"] = .string(data.base64EncodedString());document["mime"] = .string(ext=="pdf" ? "application/pdf":(ext=="html" || ext=="htm" ? "text/html":(UTType(filenameExtension:ext)?.preferredMIMEType ?? "image/png")))
                    }else if let text=String(data:data,encoding:.utf8) {
                        document["text"] = .string(String(text.prefix(200000)));document["truncated"] = .bool(text.count>200000);document["kind"] = .string(["md","markdown"].contains(ext) ? "markdown":"text")
                    }else {platform.preview(endpoint,name:name);document["kind"]="text";document["text"]="이 문서는 macOS 미리보기에서 열었습니다."}
                    self.render(.object(document))
                }
            }else{render(value)}
        }
        func render(_ value:JSONValue) {
            guard let data=try? JSONEncoder().encode(value),let literal=String(data:data,encoding:.utf8) else{return}
            view?.evaluateJavaScript("window.renderNativeDocument("+literal+")"){[weak self] _,error in if let error {self?.state.error=error.localizedDescription}}
        }
        func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage) {
            guard trusted(message.frameInfo),let body=message.body as? [String:Any],let action=body["action"] as? String,let platform=Workbench.shared else{return}
            switch action {
            case "ready":ready=true;platform.documentReady=true;request = .null;update(state.documentRequest)
            case "migration":
                guard let prefs=body["preferences"],let data=try? JSONSerialization.data(withJSONObject:prefs),data.count<=200000,let value=try? JSONDecoder().decode(JSONValue.self,from:data) else{return}
                state.importLegacyPreferences(value)
            case "source":
                guard let job=body["job"] as? String,job.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil,let raw=body["path"] as? String,raw.utf8.count<=16000,!raw.hasPrefix("//") else{return}
                var path=raw.removingPercentEncoding ?? raw;var line=0
                if let range=path.range(of:":([0-9]+)(-[0-9]+)?$",options:.regularExpression) {line=Int(path[range].dropFirst().split(separator:"-")[0]) ?? 0;path=String(path[..<range.lowerBound])}
                guard !path.isEmpty,URL(string:path)?.scheme==nil || path.hasPrefix("/") else{return}
                let endpoint="/api/jobs/"+job+"/source?path="+(path.addingPercentEncoding(withAllowedCharacters:.urlQueryAllowed.subtracting(CharacterSet(charactersIn:"&+#?"))) ?? "")
                if job != state.selectedID {Task {await state.selectJob(job);state.showDocument(["kind":"artifact","endpoint":.string(endpoint),"name":.string((path as NSString).lastPathComponent),"job":.string(job),"line":.number(Double(line))])}}
                else {state.showDocument(["kind":"artifact","endpoint":.string(endpoint),"name":.string((path as NSString).lastPathComponent),"job":.string(job),"line":.number(Double(line))])}
            case "preview","download":
                guard let endpoint=body["endpoint"] as? String,let name=body["name"] as? String,platform.validPreviewEndpoint(endpoint) else{return}
                if action=="preview"{platform.preview(endpoint,name:name)}else{platform.downloadEndpoint(endpoint,name:name)}
            case "print":
                guard let mode=body["mode"] as? String,["print","pdf"].contains(mode),let html=body["html"] as? String,html.utf8.count<=10*1024*1024,let name=body["name"] as? String else{return}
                platform.prepareReport(html,mode:mode,name:name)
            case "rendered":break
            default:break
            }
        }
        func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping @MainActor @Sendable (WKNavigationActionPolicy)->Void) {
            guard let url=action.request.url else{decisionHandler(.cancel);return}
            let base=state.baseURL
            let trustedPage=url.scheme==base.scheme && url.host==base.host && url.port==base.port && url.path=="/native-document.html"
            if action.targetFrame?.isMainFrame==false {
                decisionHandler(["about","blob"].contains(url.scheme ?? "") ? .allow:.cancel);return
            }
            if trustedPage && action.navigationType == .other {decisionHandler(.allow);return}
            if action.navigationType == .linkActivated,["http","https"].contains(url.scheme ?? "") {NSWorkspace.shared.open(url)}
            decisionHandler(.cancel)
        }
        func webView(_ webView:WKWebView,didStartProvisionalNavigation navigation:WKNavigation!) {ready=false;Workbench.shared?.documentReady=false}
        func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error){
            ready=false;Workbench.shared?.documentReady=false
            guard retries<60 else {state.error="문서를 열지 못했습니다: "+error.localizedDescription;return}
            retries += 1;retryTask?.cancel();retryTask=Task { [weak self] in
                try? await Task.sleep(for:.seconds(1));guard !Task.isCancelled,let self else{return}
                self.view?.load(URLRequest(url:self.state.baseURL.appendingPathComponent("native-document.html")))
            }
        }
    }
}
