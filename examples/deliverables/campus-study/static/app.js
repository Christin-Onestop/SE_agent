"use strict";

// 校园自习空间查询 · 前端逻辑（MOD-03）。
// 数据接口：GET /api/spaces → 数组，每项含 id/name/building/hours/source/updated_at。

const HOURS = ["全天", "上午", "下午", "晚间"];

const state = {
  spaces: [],
  building: "",
  hours: "",
  keyword: "",
};

const el = {
  building: document.getElementById("building-filter"),
  hours: document.getElementById("hours-filter"),
  keyword: document.getElementById("keyword"),
  body: document.getElementById("spaces-body"),
  status: document.getElementById("status"),
  source: document.getElementById("source"),
  updatedAt: document.getElementById("updated-at"),
};

function hoursContain(candidate, selected) {
  // 全天覆盖任意时段；其余按字符串相等匹配。
  if (candidate === "全天") return true;
  return candidate === selected;
}

function matches(item) {
  if (state.building && item.building !== state.building) return false;
  if (state.hours && !hoursContain(item.hours, state.hours)) return false;
  if (state.keyword) {
    const kw = state.keyword.trim().toLowerCase();
    if (kw && !item.name.toLowerCase().includes(kw)) return false;
  }
  return true;
}

function render() {
  const rows = state.spaces.filter(matches);
  el.body.innerHTML = rows
    .map(
      (item) =>
        "<tr>" +
        ["id", "name", "building", "hours", "source", "updated_at"]
          .map((key) => "<td>" + escapeHtml(String(item[key] ?? "")) + "</td>")
          .join("") +
        "</tr>"
    )
    .join("");
  el.status.textContent = "共 " + rows.length + " 个空间";
  if (rows.length > 0) {
    el.source.textContent = "来源：" + rows[0].source;
    el.updatedAt.textContent = "更新时间：" + rows[0].updated_at;
  }
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function populateFilters() {
  const buildings = [...new Set(state.spaces.map((item) => item.building))];
  el.building.innerHTML =
    '<option value="">全部</option>' +
    buildings.map((b) => "<option value=\"" + escapeHtml(b) + "\">" + escapeHtml(b) + "</option>").join("");
  el.hours.innerHTML =
    '<option value="">全部</option>' +
    HOURS.map((h) => "<option value=\"" + h + "\">" + h + "</option>").join("");
}

async function load() {
  try {
    const response = await fetch("/api/spaces");
    if (!response.ok) throw new Error("HTTP " + response.status);
    const data = await response.json();
    if (!Array.isArray(data)) throw new Error("接口返回不是数组");
    state.spaces = data;
    populateFilters();
    render();
  } catch (error) {
    el.status.textContent = "加载失败：" + error.message;
  }
}

el.building.addEventListener("change", () => {
  state.building = el.building.value;
  render();
});
el.hours.addEventListener("change", () => {
  state.hours = el.hours.value;
  render();
});
el.keyword.addEventListener("input", () => {
  state.keyword = el.keyword.value;
  render();
});

load();
