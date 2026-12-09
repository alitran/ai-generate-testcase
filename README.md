# Testcase Studio

Testcase Studio là website QA chạy cục bộ để biến tài liệu yêu cầu thành bản nháp testcase. Bạn có thể chọn model, trả lời các câu hỏi AI cần làm rõ, rồi tải từng phiên bản kết quả dưới dạng CSV hoặc JSON. QA cần duyệt testcase và kết quả mong đợi trước khi đưa vào sử dụng.

## 1. Chọn cách cài đặt

| Trường hợp | Cách chạy |
| --- | --- |
| Máy hiện tại đã có container `mysql84`, mạng Docker riêng và file `.env` | Chạy lệnh trong mục 2. |
| Máy mới hoặc chưa thiết lập MySQL cho Studio | Thực hiện mục 3 từ đầu. |
| Muốn chạy nhanh website bằng Python và SQLite | Xem mục 6. |
| Muốn tạo báo cáo từ terminal hoặc kiểm tra code | Xem mục 7 và 8. |

## 2. Khởi động trên máy hiện tại

Mở Docker Desktop, mở terminal ở thư mục dự án chứa `compose.yaml`, rồi chạy:

```bash
docker ps --filter name=mysql84
STUDIO_PORT=8081 docker compose up -d --build
docker compose ps
```

Nếu MySQL hiện có đang dừng, chạy `docker start mysql84` trước khi chạy Compose. Mở [Testcase Studio trên cổng 8081](http://127.0.0.1:8081). Cổng 8080 là mặc định trong Compose, còn máy hiện tại dùng 8081 vì 8080 đã được dịch vụ khác sử dụng.

Compose khởi động dịch vụ `studio` và kết nối tới MySQL local đã thiết lập. File `.env` hiện có chứa mật khẩu tài khoản ứng dụng. Giữ file này khi khởi động lại.

## 3. Cài Docker và MySQL từ đầu

### 3.1. Chuẩn bị

- Cài và mở Docker Desktop trên macOS/Windows, hoặc chạy Docker Engine cùng Docker Compose v2 trên Linux.
- Mở bản checkout của dự án. Các lệnh bên dưới chạy từ thư mục có `compose.yaml`. Dùng Bash, Zsh hoặc WSL với các ví dụ lệnh Unix. Đoạn tạo MySQL ở mục 3.3B gọi Bash để đọc mật khẩu ẩn.
- Nếu chỉ thử chế độ Demo, bạn chỉ cần Docker và database. Provider hosted cần API key, đúng model ID và kết nối tới API. Ollama cần model đã cài và endpoint mà container truy cập được.

```bash
docker compose version
docker info --format '{{.ServerVersion}}'
```

### 3.2. Tạo mạng Docker dành cho Studio

Kiểm tra mạng:

```bash
docker network inspect testcase-studio-local-mysql
```

Nếu Docker báo mạng chưa tồn tại, tạo một lần:

```bash
docker network create --internal --subnet 172.30.112.0/28 testcase-studio-local-mysql
```

`compose.yaml` gán IP `172.30.112.2` cho Studio trên mạng này. Trong cấu hình bên dưới, MySQL có IP `172.30.112.3` và alias `mysql84-testcase`. Nếu subnet trùng với mạng Docker khác, chọn subnet riêng rồi cập nhật đồng bộ IP của Studio trong `compose.yaml`, IP MySQL khi gắn mạng và phần host của tài khoản SQL.

### 3.3. Chuẩn bị MySQL 8.4

**A. Đã có container MySQL.** Ví dụ sau dùng tên `mysql84`. Nếu container đã nằm trên mạng riêng với đúng alias, chuyển sang mục 3.4.

```bash
docker network connect --ip 172.30.112.3 --alias mysql84-testcase testcase-studio-local-mysql mysql84
```

**B. Chưa có MySQL.** Tạo một container MySQL riêng bằng image chính thức. Lệnh sau yêu cầu nhập mật khẩu quản trị và lưu dữ liệu MySQL trong volume `testcase-local-mysql-data`.

```bash
bash -c '
  read -r -s -p "Mật khẩu root mới của MySQL: " MYSQL_ROOT_PASSWORD
  printf "\n"
  test -n "$MYSQL_ROOT_PASSWORD" || exit 1
  export MYSQL_ROOT_PASSWORD
  docker run -d --name mysql84 -e MYSQL_ROOT_PASSWORD \
    --network testcase-studio-local-mysql \
    --network-alias mysql84-testcase --ip 172.30.112.3 \
    --mount type=volume,source=testcase-local-mysql-data,target=/var/lib/mysql \
    mysql:8.4
'
```

Với cài mới, dùng `docker logs --tail 30 mysql84` để kiểm tra quá trình khởi tạo. Có thể mất một lúc trước khi MySQL sẵn sàng nhận kết nối.

### 3.4. Tạo schema và tài khoản riêng cho ứng dụng

Đăng nhập bằng tài khoản quản trị MySQL. Ví dụ sau dùng `root` và yêu cầu nhập mật khẩu qua terminal:

```bash
docker exec -it -e MYSQL_HISTFILE=/dev/null mysql84 mysql -uroot -p
```

Chạy SQL sau trên máy mới. Thay `REPLACE_WITH_A_LONG_RANDOM_PASSWORD` bằng mật khẩu riêng của tài khoản ứng dụng. Có thể dùng `openssl rand -hex 32` để tạo mật khẩu ngẫu nhiên tương thích với SQL và `.env`.

```sql
CREATE DATABASE testcase_studio
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER 'testcase_studio_app'@'172.30.112.2'
  IDENTIFIED BY 'REPLACE_WITH_A_LONG_RANDOM_PASSWORD';

GRANT SELECT, INSERT, UPDATE, CREATE ON testcase_studio.*
  TO 'testcase_studio_app'@'172.30.112.2';

EXIT;
```

Nếu schema hoặc tài khoản đã có, kiểm tra với quản trị viên trước khi chỉnh sửa. Studio tự tạo hai bảng `workspace` và `reports` trong schema được cấu hình. Cơ sở dữ liệu lấy thông tin đăng nhập của tài khoản ứng dụng này, còn API key trong trang Cấu hình AI dùng cho provider.

### 3.5. Tạo file `.env`

Chỉ sao chép mẫu nếu chưa có `.env`:

```bash
test -f .env || cp .env.example .env
chmod 600 .env
```

Mở `.env`, thêm dòng sau và thay giá trị bằng đúng mật khẩu của `testcase_studio_app` đã tạo ở mục 3.4:

```dotenv
STUDIO_LOCAL_MYSQL_PASSWORD=REPLACE_WITH_THE_SAME_APP_PASSWORD
```

Các giá trị sau là mặc định của `compose.yaml`. Chỉ cần khai báo trong `.env` nếu môi trường của bạn dùng giá trị khác.

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `STUDIO_LOCAL_MYSQL_HOST` | `mysql84-testcase` | Địa chỉ MySQL nhìn từ container Studio |
| `STUDIO_LOCAL_MYSQL_PORT` | `3306` | Cổng MySQL trên mạng Docker |
| `STUDIO_LOCAL_MYSQL_DATABASE` | `testcase_studio` | Schema lưu dữ liệu |
| `STUDIO_LOCAL_MYSQL_USER` | `testcase_studio_app` | Tài khoản ứng dụng |
| `STUDIO_LOCAL_MYSQL_PASSWORD` | Bắt buộc | Mật khẩu của tài khoản ứng dụng |
| `STUDIO_PORT` | `8080` | Cổng website trên máy chủ |

File `.env` có thể chứa API key và mật khẩu. Giữ file ở máy cục bộ và tránh đưa vào Git hoặc chia sẻ trong log. Khi kiểm tra cấu hình Compose, dùng cờ `--quiet` để tránh in cấu hình đã nội suy.

### 3.6. Build và kiểm tra

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
curl -fsS -o /dev/null http://127.0.0.1:8080/api/state
```

Nếu cổng 8080 đang được dùng, thay lệnh chạy bằng `STUDIO_PORT=8081 docker compose up -d --build` và dùng cổng 8081 cho URL kiểm tra. Browser mở website tại [http://127.0.0.1:8080](http://127.0.0.1:8080) hoặc [http://127.0.0.1:8081](http://127.0.0.1:8081).

## 4. Cấu hình AI và chạy thử

Mở **Cấu hình AI**, chọn provider, nhập thông tin rồi bấm **Lưu cấu hình**. Workspace mới mặc định dùng Demo.

| Provider | Giá trị nhập trên giao diện | Biến `.env` tương ứng khi dùng cấu hình mặc định |
| --- | --- | --- |
| Demo | Dùng dữ liệu Login cố định để thử luồng, không cần key | CLI nhận `--provider demo` |
| OpenAI | Model ID và API key | `OPENAI_MODEL`, `OPENAI_API_KEY` |
| Anthropic Claude | Model ID và API key | `ANTHROPIC_MODEL`, `ANTHROPIC_API_KEY`, tùy chọn `ANTHROPIC_MAX_TOKENS` |
| Google Gemini | Model ID và API key | `GEMINI_MODEL`, `GOOGLE_API_KEY` |
| OpenAI-compatible | Model ID, Endpoint URL và API key nếu endpoint yêu cầu | `OPENAI_COMPATIBLE_MODEL`, `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` |

- Khi để trống Model ID, ứng dụng đọc `AI_MODEL`, sau đó đến biến model tương ứng với provider. Model ID phải khớp với model tài khoản được phép sử dụng hoặc model đã cài trên máy.
- Với Ollama chạy trên máy chủ Docker Desktop, thường dùng `http://host.docker.internal:11434/v1`. Khi chạy website trực tiếp bên ngoài Docker trên cùng máy với Ollama, thường dùng `http://localhost:11434/v1`. Trên Linux, Ollama cần lắng nghe trên địa chỉ container có thể truy cập.
- Với endpoint tương thích thiếu JSON mode, đặt `OPENAI_COMPATIBLE_JSON_MODE=false` trong `.env` rồi tạo lại container. Khi nhập URL endpoint trên giao diện, nhập key phù hợp nếu endpoint yêu cầu. Key trong `.env` được dùng cùng endpoint cấu hình trong `.env`. Khi đổi URL trên UI, ứng dụng bỏ key cũ nếu bạn để trống key mới.
- API key đã lưu từ giao diện nằm dưới dạng văn bản trong MySQL. Giao diện hiển thị trạng thái lưu key. Với provider hosted, tài liệu và câu trả lời sẽ được gửi tới provider đã chọn.

Chạy kiểm tra đầu cuối:

1. Chọn **Demo**, lưu cấu hình.
2. Mở **Trao đổi với AI**. Dán văn bản hoặc chọn tệp UTF-8 `.md` / `.txt`, tối đa 80.000 ký tự. Có thể dùng `data/raw/login_requirements.md`.
3. Bấm **Lưu tài liệu** để lưu nháp hoặc bấm **Tạo testcase** để tạo báo cáo. Demo trả bộ testcase Login mẫu cố định.
4. Nhập câu trả lời cho một câu hỏi đang mở rồi bấm **Gửi và cập nhật testcase**. Mỗi lần cập nhật thành công tạo một phiên bản kết quả.
5. Mở **Kết quả testcase**, chọn phiên bản, xem chi tiết và tải **CSV** hoặc **JSON**. CSV chứa danh sách testcase. JSON chứa báo cáo do model trả về, gồm testcase, giả định và khoảng trống yêu cầu nếu có. Tài liệu và hỏi đáp được xem trong phần ngữ cảnh của phiên bản.

## 5. Vận hành và khắc phục lỗi

```bash
docker compose logs --tail 80 studio       # Xem log gần nhất
docker compose stop studio                 # Tạm dừng website
STUDIO_PORT=8081 docker compose up -d       # Chạy lại với cổng đã chọn
STUDIO_PORT=8081 docker compose up -d --build  # Build lại sau khi sửa code
STUDIO_PORT=8081 docker compose up -d --force-recreate  # Nạp thay đổi từ .env
```

`docker compose down` dừng website và loại bỏ container Studio. MySQL local chạy riêng và giữ dữ liệu trong volume của chính nó. Việc đổi `STUDIO_LOCAL_MYSQL_PASSWORD` trong `.env` chỉ đổi thông tin Studio dùng để kết nối. Khi đổi mật khẩu, cập nhật tài khoản trong MySQL và dùng cùng giá trị trong `.env`.

| Triệu chứng | Kiểm tra |
| --- | --- |
| `Set STUDIO_LOCAL_MYSQL_PASSWORD in .env` | Kiểm tra tên biến, giá trị và vị trí file `.env` cùng thư mục với `compose.yaml`. |
| `network ... declared as external, but could not be found` | Tạo mạng như mục 3.2. |
| `Address already in use` trên mạng Docker | Dùng `docker network inspect testcase-studio-local-mysql` để kiểm tra IP. Studio cần IP `172.30.112.2`. |
| `port is already allocated` | Chọn cổng website khác bằng `STUDIO_PORT`. |
| `Access denied for user` | Kiểm tra mật khẩu, username và phần host `172.30.112.2` của tài khoản MySQL. |
| `Unknown database` | Kiểm tra tên schema trong `.env` hoặc tạo schema theo mục 3.4. |
| `Can't connect to MySQL` hoặc lỗi phân giải hostname | Kiểm tra container MySQL đang chạy và alias `mysql84-testcase` xuất hiện trên mạng riêng. |
| Lưu cấu hình được nhưng tạo testcase thất bại | Kiểm tra provider, key, model ID và khả năng kết nối endpoint. Thử Demo để kiểm tra luồng ứng dụng. |
| Website mở nhưng không thấy kết quả cũ | Kiểm tra Studio đang kết nối đúng schema và MySQL mong muốn. Trang kết quả hiển thị các báo cáo trong database đang kết nối. |

## 6. Chạy website bằng Python và SQLite

Dùng Python 3.10 trở lên và chạy ở thư mục dự án:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
WEB_PORT=8082 python -m web.server
```

Trên Windows PowerShell, dùng `py -m venv .venv`, kích hoạt bằng `.\.venv\Scripts\Activate.ps1`, rồi đặt `$env:WEB_PORT = "8082"` trước khi chạy `python -m web.server`.

Mở [http://127.0.0.1:8082](http://127.0.0.1:8082). Nếu môi trường không đặt `MYSQL_HOST`, website lưu SQLite tại `data/processed/workspace.sqlite3`. Bạn có thể đổi đường dẫn bằng `WEB_DB_PATH`. Database SQLite khi chạy trực tiếp độc lập với MySQL của Docker.

## 7. Chạy CLI

Dùng môi trường Python ở mục 6:

```bash
python -m agents.testcase_agent --provider demo
python -m agents.testcase_agent \
  --input data/raw/login_requirements.md \
  --output-dir data/processed \
  --provider openai \
  --model YOUR_MODEL_ID
```

CLI đọc tệp `.md` hoặc `.txt` trong `data/raw/`. Nếu bỏ `--provider`, CLI dùng `AI_PROVIDER` trong môi trường hoặc `.env`. Model ưu tiên theo thứ tự `--model`, `AI_MODEL`, rồi biến model riêng của provider. Các thiết lập đã lưu trên website thuộc về workspace web.

CLI ghi `<input>_testcases.csv`, `<input>_testcases.json`, `<input>_review_notes.md` và thêm metadata thành công vào `evals/traces/traces.jsonl`. Khi so sánh nhiều lần chạy cùng một requirement, chọn thư mục output riêng cho mỗi lần vì tên tệp đầu ra dựa trên tên tài liệu.

## 8. Kiểm thử và cấu trúc dự án

```bash
python -m unittest discover -s evals/tests -v
docker compose config --quiet
```

Unit test chạy bằng provider giả. Dùng [scorecard QA](evals/scorecards/README.md) để đánh giá truy vết, độ bao phủ và căn cứ của expected result khi thử model thật.

| Đường dẫn | Vai trò |
| --- | --- |
| `compose.yaml`, `Dockerfile` | Build và chạy Studio trên Docker |
| `web/` | Giao diện, HTTP API và lưu trữ workspace |
| `agents/providers/` | Adapter cho từng provider |
| `agents/skills/testcase_generator.py` | Tạo input cho model và kiểm tra báo cáo JSON |
| `agents/tools/report_writer.py` | Xuất báo cáo |
| `prompts/` | System prompt và task prompt |
| `data/raw/`, `evals/` | Requirement mẫu, bộ test và scorecard |
