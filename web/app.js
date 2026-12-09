"use strict";

const byId = id => document.getElementById(id);
const providers = {
  demo: ["Demo", "Dữ liệu Login mẫu, dùng được ngay. Không cần API key."],
  openai: ["OpenAI", "Model và API key có thể lấy từ OPENAI_MODEL và OPENAI_API_KEY trong .env."],
  anthropic: ["Anthropic Claude", "Model và API key có thể lấy từ ANTHROPIC_MODEL và ANTHROPIC_API_KEY trong .env."],
  gemini: ["Google Gemini", "Model và API key có thể lấy từ GEMINI_MODEL và GOOGLE_API_KEY trong .env."],
  openai_compatible: ["OpenAI-compatible", "Với Ollama chạy trên máy chủ Docker, dùng http://host.docker.internal:11434/v1 và nhập model ID đã cài."],
};
const views = {"/": "conversation", "/settings": "settings", "/results": "results"};
const page = views[location.pathname];
let state;
let report;
let filename = "";
let pending = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, data) {
  const options = data === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({...data, revision: state.revision}),
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Yêu cầu thất bại.");
  return result;
}

function notice(message, error = false) {
  const node = byId("notice");
  node.textContent = message;
  node.hidden = !message;
  node.classList.toggle("error", error);
}

function renderHeader() {
  const {provider, model} = state.settings;
  byId("active-model").textContent = model ? providers[provider][0] + " · " + model : providers[provider][0];
}

function updateDocumentCount() {
  byId("document-count").textContent = byId("document").value.length.toLocaleString("vi-VN") + " ký tự";
}

function renderExchanges(target, rounds) {
  target.replaceChildren(...rounds.flat().map(item => {
    const node = element("div", undefined, "exchange");
    node.append(element("strong", item.question), element("p", item.answer));
    return node;
  }));
}

function renderConversation() {
  const {provider, model} = state.settings;
  const count = state.questions.length;
  byId("overview-provider").textContent = providers[provider][0];
  byId("overview-model").textContent = model || (provider === "demo" ? "fixture-v1" : "Theo .env");
  byId("overview-questions").textContent = count;
  byId("demo-note").hidden = provider !== "demo";
  byId("latest-link").hidden = !state.latest;
  if (state.latest) byId("latest-link").href = "/results?report=" + state.latest;
  byId("clarification-source").textContent = state.latest ?
    "Tài liệu đã dùng để tạo bản nháp #" + state.latest + " · " + state.filename :
    "Các câu hỏi AI cần bạn xác nhận.";
  byId("answers-form").hidden = !count;
  byId("no-questions").hidden = Boolean(count);
  byId("no-questions").textContent = state.latest ? "Không có câu hỏi mở cho bản nháp hiện tại." :
    "Câu hỏi sẽ xuất hiện tại đây sau khi phân tích tài liệu.";

  renderExchanges(byId("rounds"), state.rounds);

  const questions = state.questions.map((question, index) => {
    const row = element("div");
    const label = element("label", question, "field-label");
    label.htmlFor = "answer-" + index;
    const input = element("textarea");
    input.id = label.htmlFor;
    input.name = String(index);
    input.rows = 2;
    input.maxLength = 4000;
    input.placeholder = "Nhập câu trả lời";
    row.append(label, input);
    return row;
  });
  byId("questions").replaceChildren(...questions);
}

async function submit(form, path, data, waiting, success, render) {
  if (pending) return;
  pending = true;
  const controls = [...form.querySelectorAll("button, textarea, input, select")];
  controls.forEach(node => { node.disabled = true; });
  notice(waiting);
  try {
    state = await api(path, data);
    renderHeader();
    if (render) render();
    notice(success);
  } catch (error) {
    notice(error.message, true);
  } finally {
    controls.forEach(node => { node.disabled = false; });
    pending = false;
  }
}

function setupConversation() {
  const documentInput = byId("document");
  const documentForm = byId("document-form");
  const answerForm = byId("answers-form");
  const draft = state.draft || state;
  filename = draft.filename === "Nội dung nhập trực tiếp" ? "" : draft.filename;
  documentInput.value = draft.document;
  if (filename) byId("file-name").textContent = filename;
  updateDocumentCount();
  documentInput.addEventListener("input", updateDocumentCount);
  byId("file-input").addEventListener("change", async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    if (!/\.(md|txt)$/i.test(file.name) || file.size > 320000) {
      notice("Hãy chọn tệp .md hoặc .txt có kích thước tối đa 320 KB.", true);
      return;
    }
    try {
      const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
      if (text.length > 80000) throw new Error("Tệp vượt giới hạn 80.000 ký tự.");
      filename = file.name.slice(0, 200);
      documentInput.value = text;
      byId("file-name").textContent = filename;
      updateDocumentCount();
      notice("");
    } catch (error) {
      notice("Không đọc được tệp UTF-8. " + error.message, true);
    }
  });
  documentForm.addEventListener("submit", event => {
    event.preventDefault();
    const data = {document: documentInput.value, filename};
    if (event.submitter === byId("save-draft")) {
      submit(documentForm, "/api/draft", data, "Đang lưu tài liệu…", "Đã lưu tài liệu.");
    } else {
      submit(documentForm, "/api/generate", data,
        "Đang phân tích tài liệu và tạo testcase…", "Đã lưu bản nháp testcase.", renderConversation);
    }
  });
  answerForm.addEventListener("submit", event => {
    event.preventDefault();
    const answers = Object.fromEntries(new FormData(answerForm));
    submit(answerForm, "/api/clarify", {answers},
      "Đang cập nhật testcase từ câu trả lời…", "Đã lưu câu trả lời và bản nháp mới.", renderConversation);
  });
  renderConversation();
}

function setupSettings() {
  const select = byId("provider");
  const model = byId("model");
  const apiKey = byId("api-key");
  const removeKey = byId("remove-key");
  const endpoint = byId("endpoint");
  select.replaceChildren(...Object.entries(providers).map(([value, [label]]) => {
    const option = element("option", label);
    option.value = value;
    return option;
  }));
  select.value = state.settings.provider;
  function renderSettings() {
    const provider = select.value;
    const connection = state.settings.connections[provider] || {};
    const savedKey = Boolean(connection.has_api_key);
    model.value = provider === state.settings.provider ? state.settings.model : "";
    endpoint.value = connection.endpoint || "";
    apiKey.value = "";
    apiKey.placeholder = savedKey ? "Nhập key mới để thay thế" : "Nhập API key";
    removeKey.checked = false;
    byId("endpoint-fields").hidden = provider !== "openai_compatible";
    byId("api-key-fields").hidden = provider === "demo";
    byId("remove-key-field").hidden = !savedKey;
    byId("key-status").textContent = savedKey ? "Đã lưu key. Để trống để giữ key khi endpoint giữ nguyên." :
      "Chưa lưu key trên giao diện. Ollama local thường không cần key.";
    byId("provider-help").textContent = providers[provider][1];
  }
  renderSettings();
  select.addEventListener("change", renderSettings);
  apiKey.addEventListener("input", () => { if (apiKey.value) removeKey.checked = false; });
  removeKey.addEventListener("change", () => { if (removeKey.checked) apiKey.value = ""; });
  const form = byId("settings-form");
  form.addEventListener("submit", event => {
    event.preventDefault();
    const provider = select.value;
    const data = {provider, model: model.value};
    if (provider !== "demo") Object.assign(data, {api_key: apiKey.value, remove_api_key: removeKey.checked});
    if (provider === "openai_compatible") data.endpoint = endpoint.value;
    submit(form, "/api/settings", data,
      "Đang lưu cấu hình…", "Đã lưu cấu hình AI.", renderSettings);
  });
}

function caseCard(item) {
  const card = element("details");
  const body = element("div", undefined, "case-body");
  body.append(element("p", [item.test_case_id, item.requirement_ref, item.priority, item.test_type,
    item.needs_clarification ? "Cần làm rõ" : ""].filter(Boolean).join(" · "), "case-meta"));
  for (const [key, label] of [["preconditions", "Điều kiện"], ["test_data", "Dữ liệu"], ["steps", "Các bước"],
    ["expected_result", "Kết quả mong đợi"], ["clarification_question", "Câu hỏi"]]) {
    if (!item[key]) continue;
    body.append(element("h3", label));
    if (key === "steps") {
      const list = element("ol");
      list.append(...item.steps.map(step => element("li", step)));
      body.append(list);
    } else {
      body.append(element("p", String(item[key])));
    }
  }
  card.append(element("summary", item.title), body);
  return card;
}

function renderCases() {
  if (!report) return;
  const query = byId("filter").value.trim().toLocaleLowerCase("vi");
  const cases = report.report.test_cases.filter(item =>
    [item.title, item.test_case_id, item.requirement_ref].some(value => value.toLocaleLowerCase("vi").includes(query)));
  byId("cases").replaceChildren(...(cases.length ? cases.map(caseCard) :
    [element("p", "Không có testcase phù hợp.")]));
}

function renderReport() {
  const {test_cases: cases, requirement_gaps: gaps = [], assumptions = []} = report.report;
  const metrics = [[cases.length, "Testcase"], [cases.filter(item => item.needs_clarification).length, "Cần làm rõ"],
    [gaps.length, "Khoảng trống yêu cầu"]];
  byId("metrics").replaceChildren(...metrics.map(([value, label]) => {
    const card = element("div", undefined, "card metric");
    card.append(element("strong", value), element("p", label));
    return card;
  }));
  byId("report-meta").textContent = report.filename + " · " + providers[report.provider][0] + " · " + report.model;
  const downloadPath = "/api/reports/" + report.id + "/download";
  byId("download-json").href = downloadPath + ".json";
  byId("download-csv").href = downloadPath + ".csv";
  byId("report-context").hidden = !report.context;
  byId("report-context").open = false;
  if (report.context) {
    byId("report-document").textContent = report.context.document;
    renderExchanges(byId("report-rounds"), report.context.rounds);
  }
  const notes = byId("notes");
  notes.replaceChildren(element("h2", "Ghi chú QA"));
  for (const [title, items] of [["Khoảng trống yêu cầu", gaps], ["Giả định", assumptions]]) {
    if (!items.length) continue;
    const list = element("ul");
    list.append(...items.map(item => element("li", String(item))));
    notes.append(element("h3", title), list);
  }
  if (!gaps.length && !assumptions.length) notes.append(element("p", "Không có ghi chú trong báo cáo này."));
  renderCases();
}

async function setupResults() {
  const records = await api("/api/reports");
  byId("results-empty").hidden = records.length > 0;
  if (!records.length) return;
  const select = byId("report-select");
  select.replaceChildren(...records.map(row => {
    const date = new Date(row.created_at).toLocaleString("vi-VN");
    const option = element("option", "#" + row.id + " · " + row.filename + " · " + date);
    option.value = row.id;
    return option;
  }));
  const selected = new URLSearchParams(location.search).get("report");
  if (records.some(row => String(row.id) === selected)) select.value = selected;

  async function loadReport() {
    select.disabled = true;
    try {
      report = await api("/api/reports/" + select.value);
      renderReport();
      byId("report-panel").hidden = false;
      history.replaceState(null, "", "/results?report=" + report.id);
      notice("");
    } catch (error) {
      if (report) select.value = report.id;
      notice(error.message, true);
    } finally {
      select.disabled = false;
    }
  }

  select.addEventListener("change", loadReport);
  byId("filter").addEventListener("input", renderCases);
  await loadReport();
}

async function init() {
  if (!page) return;
  const link = document.querySelector('nav a[data-page="' + location.pathname + '"]');
  link.setAttribute("aria-current", "page");
  byId("breadcrumb").textContent = byId(page).querySelector("h1").textContent;
  try {
    state = await api("/api/state");
    renderHeader();
    byId(page).hidden = false;
    if (page === "conversation") setupConversation();
    if (page === "settings") setupSettings();
    if (page === "results") await setupResults();
  } catch (error) {
    notice(error.message, true);
  }
}

init();
