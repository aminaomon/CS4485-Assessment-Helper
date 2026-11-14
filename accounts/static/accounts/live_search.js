// Type-to-filter for the committee record tables.
// data-live-mode="client" hides rows already on the page (about 100ms).
// data-live-mode="fetch" loads the table partial when the list is paginated or the
// page was already filtered by the server (about 250ms). Same path either way:
// swap the delay and the body of apply() if a later page size needs the fetch.
(function () {
  var COURSE = /^([a-z]{2,4})[-_]?(\d{3,4}[a-z]?)$/;

  function tokens(value) {
    var words = value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    var out = [];
    words.forEach(function (word) {
      var match = COURSE.exec(word);
      if (match) out.push(match[1], match[2]);
      else out.push(word);
    });
    return out;
  }

  // A class or section number has to match the whole number, so 9000 does not match 90003.
  function tokenIn(blob, token) {
    if (/^\d+$/.test(token)) return new RegExp("(^|\\s)" + token + "(\\s|$)").test(blob);
    return blob.indexOf(token) !== -1;
  }

  function statusMatches(row, select) {
    if (!select || !select.value) return true;
    var status = row.getAttribute("data-status") || "";
    if (select.name === "due" && select.value === "due") return status === "due" || status === "overdue";
    return status === select.value;
  }

  function emptyMessage(query, statusOn) {
    var text = query.trim().replace(/\s+/g, " ");
    if (text && statusOn) return 'No records match "' + text + '" with this status filter.';
    if (text) return 'No records match "' + text + '".';
    return "No records match this status filter.";
  }

  function writeUrl(form, input, select) {
    var params = new URLSearchParams(window.location.search);
    var query = input.value.trim().replace(/\s+/g, " ");
    if (query) params.set("q", query);
    else params.delete("q");
    if (select) {
      if (select.value) params.set(select.name, select.value);
      else params.delete(select.name);
    }
    params.delete("page");
    var next = params.toString();
    window.history.replaceState(null, "", next ? "?" + next : window.location.pathname);
    document.querySelectorAll("form.management-semester-filter").forEach(function (semesterForm) {
      var field = semesterForm.querySelector('input[name="q"]');
      if (!field && query) {
        field = document.createElement("input");
        field.type = "hidden";
        field.name = "q";
        semesterForm.appendChild(field);
      }
      if (field) field.value = query;
      if (!select) return;
      var status = semesterForm.querySelector('input[name="' + select.name + '"]');
      if (!status && select.value) {
        status = document.createElement("input");
        status.type = "hidden";
        status.name = select.name;
        semesterForm.appendChild(status);
      }
      if (status) status.value = select.value;
    });
  }

  function updateCount(count, shown, filtering) {
    if (!count) return;
    var total = count.getAttribute("data-total") || String(shown);
    if (!filtering && count.hasAttribute("data-idle")) {
      count.hidden = false;
      count.textContent = count.getAttribute("data-idle");
      return;
    }
    if (!filtering) {
      count.hidden = true;
      return;
    }
    count.hidden = false;
    count.textContent = "Showing " + shown + " of " + total + " records.";
  }

  function filterRows(root, input, select) {
    var words = tokens(input.value);
    var filtering = words.length > 0 || !!(select && select.value);
    var rows = root.querySelectorAll("tbody tr[data-search]");
    var shown = 0;
    rows.forEach(function (row) {
      var blob = (row.getAttribute("data-search") || "");
      var match = words.every(function (word) { return tokenIn(blob, word); }) && statusMatches(row, select);
      row.hidden = !match;
      if (match) shown += 1;
    });
    var empty = root.querySelector(".search-empty");
    if (empty) {
      empty.hidden = rows.length === 0 || shown !== 0 || !filtering;
      var message = empty.querySelector(".search-empty-message");
      if (message) message.textContent = emptyMessage(input.value, !!(select && select.value));
    }
    updateCount(root.querySelector(".record-search-count"), shown, filtering);
  }

  function fetchRows(root) {
    if (root._searchAbort) root._searchAbort.abort();
    var controller = new AbortController();
    root._searchAbort = controller;
    var url = window.location.pathname + window.location.search;
    fetch(url, {
      headers: { "X-Live-Search": "1" },
      credentials: "same-origin",
      signal: controller.signal,
    }).then(function (response) {
      if (!response.ok) throw new Error("search failed");
      return response.text();
    }).then(function (html) {
      var box = root.querySelector("[data-live-results]");
      if (box) box.innerHTML = html;
      var incoming = box && box.querySelector(".live-semester-counts");
      var bar = document.querySelector("[data-semester-counts]");
      if (incoming && bar) bar.textContent = incoming.textContent;
    }).catch(function (error) {
      if (error.name === "AbortError") return;
    });
  }

  document.querySelectorAll("[data-live-search]").forEach(function (root) {
    var form = root.querySelector("form.record-search");
    var input = form && form.querySelector('input[name="q"]');
    if (!form || !input) return;
    var select = form.querySelector("select");
    var clearButton = form.querySelector(".search-clear");
    var mode = root.getAttribute("data-live-mode") === "fetch" || root.querySelector(".pagination") ? "fetch" : "client";
    var wait = mode === "fetch" ? 250 : 100;
    var timer = 0;

    function syncClear() {
      if (clearButton) clearButton.hidden = input.value.length === 0;
    }

    function apply() {
      writeUrl(form, input, select);
      if (mode === "fetch") fetchRows(root);
      else filterRows(root, input, select);
    }

    function schedule() {
      window.clearTimeout(timer);
      timer = window.setTimeout(apply, wait);
    }

    function clearText() {
      input.value = "";
      syncClear();
      apply();
      input.focus();
    }

    function clearAll() {
      input.value = "";
      if (select) select.value = "";
      syncClear();
      apply();
      input.focus();
    }

    input.addEventListener("input", function () {
      syncClear();
      schedule();
    });
    input.addEventListener("search", function () {
      syncClear();
      schedule();
    });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && input.value) {
        event.preventDefault();
        clearText();
      }
    });
    if (select) select.addEventListener("change", function () {
      window.clearTimeout(timer);
      apply();
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      window.clearTimeout(timer);
      syncClear();
      apply();
    });
    root.addEventListener("click", function (event) {
      if (event.target.closest(".search-clear")) {
        event.preventDefault();
        clearText();
      } else if (event.target.closest(".search-reset")) {
        event.preventDefault();
        clearAll();
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      var tag = (event.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || event.target.isContentEditable) return;
      event.preventDefault();
      input.focus();
    });
    syncClear();
  });
})();
