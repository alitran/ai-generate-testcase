"""Local, single-workspace web interface for the testcase generator."""
from __future__ import annotations

import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from agents.providers import SUPPORTED_PROVIDERS, build_provider, resolve_model
from agents.skills.testcase_generator import build_generation_input, parse_json_report
from agents.testcase_agent import PROJECT_ROOT, load_prompt
from agents.tools.report_writer import write_csv
from web.storage import RequestError, Workspace

ASSETS = Path(__file__).parent
MAX_BODY = 512 * 1024
MAX_DOCUMENT = 80_000
MAX_ANSWER = 4_000


def public_state(state):
    settings = state["settings"]
    connections = state.get("connections", {})
    return {
        "settings": {
            "provider": settings["provider"],
            "model": settings["model"],
            "connections": {
                provider: {"has_api_key": bool(config.get("api_key")), "endpoint": config.get("endpoint", "")}
                for provider, config in connections.items()
            },
        },
        "draft": state.get("draft"),
        **{key: state[key] for key in ("document", "filename", "rounds", "questions", "latest", "revision")},
    }


def field(data, key, limit, *, required=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise RequestError(f"Trường {key} phải là văn bản {'không rỗng và ' if required else ''}tối đa {limit:,} ký tự.")
    return value.strip()


def validate_endpoint(endpoint):
    try:
        url = urlsplit(endpoint)
        if (url.scheme in {"http", "https"} and url.hostname and url.port != 0
                and url.username is None and url.password is None and not url.query and not url.fragment
                and not any(char.isspace() or ord(char) < 32 or char == "\\" for char in endpoint)):
            return endpoint.rstrip("/")
    except ValueError:
        pass
    raise RequestError("Endpoint phải là URL http:// hoặc https://, không chứa thông tin đăng nhập, query hoặc fragment.")


def update_settings(state, data):
    provider = field(data, "provider", 32, required=True)
    model = field(data, "model", 200)
    if provider not in SUPPORTED_PROVIDERS:
        raise RequestError("Provider chưa được hỗ trợ.")
    if provider != "demo":
        connections = state.setdefault("connections", {})
        previous = connections.get(provider, {})
        config = dict(previous)
        api_key = field(data, "api_key", 4096)
        remove_key = data.get("remove_api_key", False)
        if not isinstance(remove_key, bool) or (remove_key and api_key):
            raise RequestError("Chỉ chọn một thao tác cập nhật API key.")
        if api_key and any(char.isspace() or not char.isascii() or not char.isprintable() for char in api_key):
            raise RequestError("API key phải là chuỗi ký tự ASCII không chứa khoảng trắng.")
        if provider == "openai_compatible" and "endpoint" in data:
            endpoint = field(data, "endpoint", 2048)
            config["endpoint"] = validate_endpoint(endpoint) if endpoint else ""
        if remove_key or config.get("endpoint") != previous.get("endpoint"):
            config.pop("api_key", None)
        if api_key:
            config["api_key"] = api_key
        connections[provider] = config
    state["settings"] = {"provider": provider, "model": model}


def generate(state):
    settings = state["settings"]
    try:
        model = resolve_model(settings["provider"], settings["model"])
    except ValueError as exc:
        raise RequestError(str(exc)) from exc

    clarifications = [item for group in state["rounds"] for item in group]
    context = state["document"]
    if clarifications:
        context += "\n\nCác câu hỏi và câu trả lời từ người dùng:\n" + json.dumps(
            clarifications, ensure_ascii=False
        )
    system = load_prompt("system/testcase_writer.txt")
    task = build_generation_input(load_prompt("tasks/generate_testcases.txt"), context)
    task += "\nDùng các câu trả lời đã xác nhận để cập nhật testcase. Chỉ hỏi lại khi vẫn còn thiếu thông tin."
    try:
        connection = state.get("connections", {}).get(settings["provider"], {})
        provider = build_provider(
            settings["provider"], api_key=connection.get("api_key"), base_url=connection.get("endpoint"),
        )
        output = provider.generate(system_prompt=system, user_input=task, model=model)
    except Exception as exc:
        raise RequestError("Không gọi được model. Kiểm tra provider, model, API key hoặc endpoint.", 502) from exc
    try:
        report = parse_json_report(output)
    except ValueError as exc:
        raise RequestError("Model trả về báo cáo sai cấu trúc. Hãy thử lại hoặc chọn model khác.", 502) from exc

    questions = [
        item.strip() for item in report.get("requirement_gaps", []) if isinstance(item, str) and item.strip()
    ]
    questions.extend(
        case["clarification_question"].strip() or f"Cần xác nhận kết quả mong đợi cho {case['test_case_id']}?"
        for case in report["test_cases"] if case["needs_clarification"]
    )
    state["questions"] = list(dict.fromkeys(questions))
    return report, model


class Handler(BaseHTTPRequestHandler):
    workspace: Workspace

    def send_content(self, payload, mime, status=200, download=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if download is not None:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, data, status=200, download=None):
        self.send_content(json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", status, download)

    def send_state(self, state):
        self.send_json(public_state(state))

    def do_GET(self):
        self.dispatch(self.get)

    def do_POST(self):
        self.dispatch(self.post)

    def dispatch(self, route):
        try:
            host = urlsplit("//" + self.headers.get("Host", "")).hostname
            if host not in {"localhost", "127.0.0.1", "::1"}:
                raise RequestError("Hãy mở workspace bằng địa chỉ loopback.", 403)
            route(urlsplit(self.path).path)
        except RequestError as exc:
            self.send_json({"error": str(exc)}, exc.status)
        except Exception as exc:
            self.log_error("Request failed (%s)", type(exc).__name__)
            self.send_json({"error": "Ứng dụng gặp lỗi nội bộ."}, 500)

    def get(self, path):
        assets = {
            "/": ("index.html", "text/html"),
            "/settings": ("index.html", "text/html"),
            "/results": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if path in assets:
            name, mime = assets[path]
            self.send_content((ASSETS / name).read_bytes(), mime + "; charset=utf-8")
        elif path == "/api/state":
            self.send_state(self.workspace.state())
        elif path == "/api/reports":
            self.send_json(self.workspace.reports())
        elif path.startswith("/api/reports/"):
            parts = path.split("/")
            if len(parts) not in (4, 5) or not parts[3].isascii() or not parts[3].isdigit() or len(parts[3]) > 18:
                raise RequestError("Không tìm thấy báo cáo.", 404)
            result = self.workspace.report(int(parts[3]))
            if len(parts) == 4:
                self.send_json(result)
            elif parts[4] in {"download", "download.json"}:
                self.send_json(result["report"], download=f"testcases-{result['id']}.json")
            elif parts[4] == "download.csv":
                output = io.StringIO(newline="")
                write_csv(result["report"], output)
                self.send_content(output.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                                  download=f"testcases-{result['id']}.csv")
            else:
                raise RequestError("Không tìm thấy báo cáo.", 404)
        else:
            raise RequestError("Không tìm thấy trang.", 404)

    def post(self, path):
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise RequestError("Yêu cầu phải đến từ workspace này.", 403)
        if self.headers.get_content_type() != "application/json":
            raise RequestError("Yêu cầu phải có định dạng JSON.", 415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise RequestError("Kích thước yêu cầu không hợp lệ.") from exc
        if not 0 < size <= MAX_BODY:
            raise RequestError("Yêu cầu quá lớn hoặc không có nội dung.", 413)
        try:
            data = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError) as exc:
            raise RequestError("JSON không hợp lệ.") from exc
        if not isinstance(data, dict):
            raise RequestError("Dữ liệu phải là một JSON object.")

        state = self.workspace.state()
        if data.get("revision") != state["revision"]:
            raise RequestError("Workspace vừa thay đổi. Hãy tải lại và thử lại.", 409)
        if path == "/api/settings":
            update_settings(state, data)
            self.send_state(self.workspace.save(state))
        elif path in {"/api/draft", "/api/generate"}:
            document = field(data, "document", MAX_DOCUMENT, required=True)
            filename = field(data, "filename", 200) or "Nội dung nhập trực tiếp"
            state["draft"] = {"document": document, "filename": filename}
            if path == "/api/draft":
                self.send_state(self.workspace.save(state))
            else:
                state.update(document=document, filename=filename, rounds=[])
                self.send_state(self.workspace.save(state, generate(state)))
        elif path == "/api/clarify":
            if not state["questions"]:
                raise RequestError("Hiện không có câu hỏi cần trả lời.")
            answers = data.get("answers")
            if not isinstance(answers, dict):
                raise RequestError("Câu trả lời không hợp lệ.")
            group = []
            for index, question in enumerate(state["questions"]):
                answer = field(answers, str(index), MAX_ANSWER)
                if answer:
                    group.append({"question": question, "answer": answer})
            if not group:
                raise RequestError("Hãy trả lời ít nhất một câu hỏi.")
            if len(state["rounds"]) >= 15:
                raise RequestError("Đã đạt giới hạn 15 lượt làm rõ. Hãy gộp các xác nhận vào tài liệu và tạo lượt mới.")
            state["rounds"].append(group)
            self.send_state(self.workspace.save(state, generate(state)))
        else:
            raise RequestError("Không tìm thấy chức năng.", 404)


def main():
    load_dotenv(PROJECT_ROOT / ".env")
    os.umask(0o077)
    db_path = Path(os.getenv("WEB_DB_PATH", PROJECT_ROOT / "data/processed/workspace.sqlite3"))
    Handler.workspace = Workspace(db_path, mysql_host=os.getenv("MYSQL_HOST", ""))
    address = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "8080"))
    with ThreadingHTTPServer((address, port), Handler) as server:
        print(f"Testcase Studio is serving on http://{address}:{port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
