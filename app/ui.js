"use strict";

const $ = selector => document.querySelector(selector);
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const labels = {
  matched: "Совпадает", different: "Расхождение", left: "Только в моём акте",
  right: "Только у поставщика", review: "Требует проверки",
};
const fields = [["number", "Номер"], ["date", "Дата"], ["amount", "Сумма"], ["comment", "Комментарий"]];
const acts = [];
const resultComments = new Map();
const pageSize = 100;
let sequence = 0;
let results = null;
let resultPage = 0;

function rowFrom(data = {}) {
  return { number: "", date: "", amount: "", comment: "", ...data, id: ++sequence };
}

function tableHeader(table, columns) {
  const line = table.createTHead().insertRow();
  for (const column of columns) {
    const header = make("th", column);
    header.scope = "col";
    line.append(header);
  }
}

function invalidateReport() {
  $("#report").hidden = true;
  $("#report-actions").hidden = true;
  $("#report").replaceChildren();
}

function refreshButtons() {
  $("#compare").disabled = acts.some(act => act.busy || !act.rows.length);
  $("#make-report").disabled = results === null;
}

function invalidate() {
  if (results !== null) {
    results = null;
    $("#comparison-feedback").textContent = "";
    $("#result-count").textContent = "";
    $("#results-body").className = "panel empty";
    $("#results-body").textContent = "Акты изменились. Запустите сверку ещё раз.";
  }
  invalidateReport();
  refreshButtons();
}

function pageControls(page, count, onChange) {
  const line = make("div", undefined, "page-controls");
  if (count < 2) return line;
  for (const step of [-1, 1]) {
    if (step === 1) line.append(make("span", (page + 1) + " / " + count, "muted"));
    const button = make("button", step < 0 ? "Назад" : "Далее", "button link");
    button.type = "button";
    button.disabled = page + step < 0 || page + step >= count;
    button.addEventListener("click", () => onChange(page + step));
    line.append(button);
  }
  return line;
}

function renderAct(act) {
  act.status.hidden = !act.filename && !act.error && !act.busy;
  act.status.classList.toggle("error", Boolean(act.error));
  act.status.textContent = act.busy ? "Читаю " + act.busy + "…" : act.error || act.filename;
  act.count.textContent = act.rows.length ? "Строк: " + act.rows.length : "";
  act.warningBox.hidden = !act.warnings.length;
  act.warningBox.replaceChildren();
  if (act.warnings.length) {
    const list = make("ul");
    act.warnings.forEach(warning => list.append(make("li", warning)));
    const label = make("label", undefined, "check");
    const verified = make("input");
    verified.type = "checkbox";
    verified.checked = act.verified;
    verified.addEventListener("change", () => {
      act.verified = verified.checked;
      invalidateReport();
    });
    label.append(verified, "Проверена полнота строк в этом акте");
    act.warningBox.append(list, label);
  }

  const editor = act.editor;
  editor.hidden = !act.rows.length;
  editor.replaceChildren();
  if (!act.rows.length) return;
  const pages = Math.ceil(act.rows.length / pageSize);
  act.page = Math.min(act.page, pages - 1);
  const table = make("table");
  tableHeader(table, [...fields.map(([, title]) => title), ""]);
  const body = table.createTBody();
  const start = act.page * pageSize;
  act.rows.slice(start, start + pageSize).forEach((row, index) => {
    const tr = body.insertRow();
    if (row.source) tr.title = row.source;
    for (const [field, title] of fields) {
      const input = make(field === "comment" ? "textarea" : "input");
      if (field === "comment") input.rows = 1;
      if (field === "date") input.placeholder = "ДД.ММ.ГГГГ";
      if (field === "amount") input.inputMode = "decimal";
      input.maxLength = field === "comment" ? 500 : 150;
      input.value = row[field];
      input.setAttribute("aria-label", title + ", строка " + (start + index + 1) + ", " + act.title);
      input.addEventListener("input", () => {
        row[field] = input.value;
        if (field !== "comment") invalidate();
        else invalidateReport();
      });
      tr.insertCell().append(input);
    }
    const remove = make("button", "×", "remove");
    remove.type = "button";
    remove.setAttribute("aria-label", "Удалить строку " + (start + index + 1));
    remove.addEventListener("click", () => {
      act.rows.splice(start + index, 1);
      renderAct(act);
      invalidate();
    });
    tr.insertCell().append(remove);
  });
  editor.append(table, pageControls(act.page, pages, page => {
    act.page = page;
    renderAct(act);
    editor.scrollTop = 0;
  }));
}

async function loadAct(act, file) {
  if (!file) return;
  const ticket = ++act.ticket;
  act.busy = file.name;
  act.error = "";
  renderAct(act);
  refreshButtons();
  try {
    if (!/\.(pdf|xlsx|docx)$/i.test(file.name)) throw new Error("Выберите PDF, Excel (.xlsx) или Word (.docx).");
    if (!file.size || file.size > 40 * 1024 * 1024) throw new Error("Выберите непустой файл размером до 40 МБ.");
    const response = await fetch("import", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream", "X-Act-File": encodeURIComponent(file.name) },
      body: file,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    if (ticket !== act.ticket) return;
    Object.assign(act, {
      rows: data.rows.map(rowFrom), filename: file.name, warnings: data.warnings, verified: false, page: 0,
    });
    resultComments.clear();
    invalidate();
  } catch (error) {
    if (ticket === act.ticket) {
      act.error = (error instanceof TypeError ? "Соединение с приложением прервано. Откройте его снова." : error.message)
        + (act.filename ? " Используется прежний файл «" + act.filename + "»." : "");
    }
  } finally {
    if (ticket === act.ticket) {
      act.busy = "";
      renderAct(act);
      refreshButtons();
    }
  }
}

for (const title of ["Мой акт сверки", "Акт поставщика"]) {
  const article = $("#act-template").content.firstElementChild.cloneNode(true);
  article.querySelector("h3").textContent = title;
  const input = article.querySelector("input");
  const drop = article.querySelector(".drop");
  const act = {
    title, rows: [], warnings: [], verified: false, filename: "", error: "", busy: "", ticket: 0, page: 0,
    status: article.querySelector(".file-status"), count: article.querySelector(".row-count"),
    warningBox: article.querySelector(".warnings"), editor: article.querySelector(".editor"),
  };
  article.querySelector(".choose").addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    void loadAct(act, input.files[0]);
    input.value = "";
  });
  drop.addEventListener("dragover", event => {
    event.preventDefault();
    drop.classList.add("dragging");
  });
  drop.addEventListener("dragleave", event => {
    if (!drop.contains(event.relatedTarget)) drop.classList.remove("dragging");
  });
  drop.addEventListener("drop", event => {
    event.preventDefault();
    drop.classList.remove("dragging");
    void loadAct(act, event.dataTransfer.files[0]);
  });
  article.querySelector(".add").addEventListener("click", () => {
    act.rows.push(rowFrom());
    act.page = Math.floor((act.rows.length - 1) / pageSize);
    renderAct(act);
    act.editor.querySelector("tbody tr:last-child input")?.focus();
    invalidate();
  });
  $("#acts").append(article);
  acts.push(act);
}

function resultKey(item) {
  return [item.left?.id ?? "", item.right?.id ?? ""].join("/");
}

function operation(cell, row, showComment) {
  cell.classList.add("operation");
  if (!row) {
    cell.textContent = "—";
    return;
  }
  cell.append(make("strong", row.number || "Без номера"));
  const cents = Reconcile.amount(row.amount);
  const formatted = cents === null ? row.amount || "Сумма не указана" : new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(cents / 100);
  cell.append(make("span", [row.date || "Без даты", formatted].join(" · "), "details"));
  if (showComment && row.comment.trim()) cell.append(make("span", row.comment, "details"));
}

function metrics() {
  const amounts = Object.fromEntries(Object.keys(labels).map(key => [key, 0]));
  for (const item of results) amounts[item.status] += 1;
  return amounts;
}

function renderResults() {
  const container = $("#results-body");
  container.className = "panel";
  container.replaceChildren();
  const counts = make("div", undefined, "metrics");
  for (const [key, count] of Object.entries(metrics())) {
    counts.append(make("span", labels[key] + " · " + count, "metric " + key));
  }
  $("#result-count").textContent = "Позиций: " + results.length;
  const wrapper = make("div", undefined, "results-scroll");
  const table = make("table", undefined, "results-table");
  tableHeader(table, ["Мой акт", "Акт поставщика", "Результат", "Комментарий к сверке"]);
  const body = table.createTBody();
  for (const item of results.slice(resultPage * pageSize, (resultPage + 1) * pageSize)) {
    const row = body.insertRow();
    operation(row.insertCell(), item.left, false);
    operation(row.insertCell(), item.right, false);
    const state = row.insertCell();
    state.append(make("span", labels[item.status], "tag " + item.status), make("span", item.detail, "details"));
    const input = make("textarea");
    input.rows = 1;
    input.maxLength = 500;
    input.placeholder = "Добавить комментарий";
    input.setAttribute("aria-label", "Комментарий к сверке " + (item.left?.number || item.right?.number || ""));
    input.value = resultComments.get(resultKey(item)) || "";
    input.addEventListener("input", () => {
      resultComments.set(resultKey(item), input.value);
      invalidateReport();
    });
    row.insertCell().append(input);
  }
  wrapper.append(table);
  container.append(counts, wrapper, pageControls(resultPage, Math.ceil(results.length / pageSize), page => {
    resultPage = page;
    renderResults();
  }));
}

$("#compare").addEventListener("click", () => {
  const rank = { different: 0, left: 1, right: 2, review: 3, matched: 4 };
  results = Reconcile.compare(acts[0].rows, acts[1].rows, $("#check-date").checked)
    .sort((a, b) => rank[a.status] - rank[b.status]);
  resultPage = 0;
  invalidateReport();
  renderResults();
  refreshButtons();
  $("#comparison-feedback").textContent = "Сверка завершена. Добавьте комментарии к нужным позициям.";
});
$("#check-date").addEventListener("change", invalidate);
$("#general-note").addEventListener("input", invalidateReport);

$("#make-report").addEventListener("click", () => {
  const report = $("#report");
  const counts = metrics();
  const hasDifferences = counts.different + counts.left + counts.right > 0;
  const incomplete = acts.some(act => act.warnings.length && !act.verified) || counts.review > 0;
  const title = hasDifferences ? "Протокол несоответствий" : incomplete
    ? "Протокол сверки · требуется проверка" : "Протокол соответствия";
  report.replaceChildren(make("h3", title));
  report.append(
    make("p", new Intl.DateTimeFormat("ru-RU", { dateStyle: "long", timeStyle: "short" }).format(new Date())),
    make("p", acts.map(act => act.title + " — " + (act.filename || "ручной ввод")).join("\n")),
    make("p", "Поля сверки — номер, сумма" + ($("#check-date").checked ? ", дата." : ".")),
    make("p", Object.entries(counts).map(([key, count]) => labels[key] + " — " + count).join(" · ")),
  );
  if (incomplete) report.append(make("p", "Остаются строки или предупреждения импорта, которые нужно проверить."));
  for (const act of acts) {
    if (act.warnings.length) {
      report.append(make("p", act.title + " — " + act.warnings.join(" ") + (act.verified ? " Полнота строк подтверждена." : "")));
    }
  }
  const note = $("#general-note").value.trim();
  if (note) report.append(make("p", "Общий комментарий — " + note));
  const table = make("table", undefined, "report-table");
  tableHeader(table, ["Мой акт", "Акт поставщика", "Результат", "Комментарий к сверке"]);
  const body = table.createTBody();
  for (const item of results) {
    const row = body.insertRow();
    operation(row.insertCell(), item.left, true);
    operation(row.insertCell(), item.right, true);
    const result = row.insertCell();
    result.append(make("strong", labels[item.status]), make("span", item.detail, "details"));
    row.insertCell().textContent = resultComments.get(resultKey(item))?.trim() || "—";
  }
  report.append(table);
  report.hidden = false;
  $("#report-actions").hidden = false;
  report.scrollIntoView({ block: "nearest" });
});
$("#print").addEventListener("click", () => window.print());

$("#demo").addEventListener("click", () => {
  if (acts.some(act => act.rows.length || act.filename || act.busy) && !window.confirm("Заменить текущие акты демонстрационными данными?")) return;
  const sample = [
    [["УПД-101", "01.11.2026", "12450.00"], ["УПД-102", "04.11.2026", "8150.00"], ["ПП-188", "06.11.2026", "3600.00"]],
    [["УПД-101", "01.11.2026", "12450.00"], ["УПД-102", "05.11.2026", "8250.00"], ["УПД-115", "08.11.2026", "1950.00"]],
  ];
  acts.forEach((act, index) => {
    act.ticket += 1;
    Object.assign(act, {
      filename: "Демонстрационный акт", busy: "", error: "", warnings: [], verified: false, page: 0,
      rows: sample[index].map(([number, date, amount]) => rowFrom({ number, date, amount })),
    });
    renderAct(act);
  });
  resultComments.clear();
  $("#general-note").value = "";
  invalidate();
  $("#comparison-feedback").textContent = "Пример загружен. Нажмите «Сверить акты».";
});
setInterval(() => { void fetch("ping").catch(() => {}); }, 60000);
