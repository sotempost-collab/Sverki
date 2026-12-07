"use strict";

(() => {
  const normalize = value => String(value ?? "").trim().replace(/\s+/g, " ").toLocaleUpperCase("ru");
  function amount(value) {
    let text = String(value ?? "").trim().replace(/\s/g, "").replace(",", ".");
    if (/^\(.+\)$/.test(text)) text = "-" + text.slice(1, -1);
    if (!/^[+-]?\d{1,13}(?:\.\d{1,2})?$/.test(text)) return null;
    const [whole, cents = ""] = text.replace(/^[+-]/, "").split(".");
    return (text.startsWith("-") ? -1 : 1) * (Number(whole) * 100 + Number(cents.padEnd(2, "0")));
  }

  function day(value) {
    const text = String(value ?? "").trim();
    const dotted = /^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$/.exec(text);
    const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    if (!dotted && !iso) return "";
    const [year, month, date] = (iso ? iso.slice(1) : [dotted[3], dotted[2], dotted[1]]).map(Number);
    if (year < 1900 || year > 9999) return "";
    const parsed = new Date(Date.UTC(year, month - 1, date));
    if (parsed.getUTCFullYear() !== year || parsed.getUTCMonth() !== month - 1 || parsed.getUTCDate() !== date) return "";
    return [year, String(month).padStart(2, "0"), String(date).padStart(2, "0")].join("-");
  }

  function compare(left, right, checkDate) {
    const groups = new Map();
    const results = [];
    function add(row, side) {
      const number = normalize(row.number);
      if (!number || amount(row.amount) === null) {
        results.push({
          left: side === 0 ? row : null, right: side === 1 ? row : null,
          status: "review", detail: "Проверьте номер и сумму документа.",
        });
        return;
      }
      if (!groups.has(number)) groups.set(number, [[], []]);
      groups.get(number)[side].push(row);
    }
    left.forEach(row => add(row, 0));
    right.forEach(row => add(row, 1));

    function pair(first, second) {
      const differences = [];
      const invalid = checkDate && (!day(first.date) || !day(second.date));
      if (amount(first.amount) !== amount(second.amount)) differences.push("Сумма");
      if (checkDate && !invalid && day(first.date) !== day(second.date)) differences.push("Дата");
      if (invalid) differences.push("Проверьте отсутствующую или некорректную дату");
      results.push({
        left: first, right: second,
        status: invalid ? "review" : differences.length ? "different" : "matched",
        detail: differences.join(". ") || "Проверенные поля совпадают.",
      });
    }

    function exactKey(row) {
      return JSON.stringify([amount(row.amount), checkDate ? day(row.date) : ""]);
    }

    for (const [firstGroup, secondGroup] of groups.values()) {
      const secondByValue = new Map();
      for (const row of secondGroup) {
        const key = exactKey(row);
        if (!secondByValue.has(key)) secondByValue.set(key, []);
        secondByValue.get(key).push(row);
      }
      const firstRest = [];
      const used = new Set();
      for (const row of firstGroup) {
        const candidate = secondByValue.get(exactKey(row))?.pop();
        if (candidate) {
          used.add(candidate.id);
          pair(row, candidate);
        } else {
          firstRest.push(row);
        }
      }
      const secondRest = secondGroup.filter(row => !used.has(row.id));
      if (firstRest.length === 1 && secondRest.length === 1) {
        pair(firstRest[0], secondRest[0]);
        continue;
      }
      const ambiguous = Boolean(firstRest.length && secondRest.length);
      const detail = "Повторяющийся номер. Уточните, какие операции соответствуют друг другу.";
      firstRest.forEach(row => results.push({
        left: row, right: null, status: ambiguous ? "review" : "left",
        detail: ambiguous ? detail : "Документ отсутствует в акте поставщика.",
      }));
      secondRest.forEach(row => results.push({
        left: null, right: row, status: ambiguous ? "review" : "right",
        detail: ambiguous ? detail : "Документ отсутствует в моём акте.",
      }));
    }
    return results;
  }

  const api = { amount, day, compare };
  if (typeof module !== "undefined") module.exports = api;
  else window.Reconcile = api;
})();
