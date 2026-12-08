// 404 Yeonseo: theme toggle + tag picker. Pages still work without JS.
(function () {
  // ---- theme ----
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-theme-toggle]")) return;
    var root = document.documentElement;
    if (root.dataset.theme === "dark") {
      delete root.dataset.theme;
      localStorage.setItem("theme", "light");
    } else {
      root.dataset.theme = "dark";
      localStorage.setItem("theme", "dark");
    }
  });

  // ---- tag picker ----
  function initTagPicker(picker) {
    var options = picker.querySelector("[data-tag-options]");
    var input = picker.querySelector("[data-tag-input]");
    var addButton = picker.querySelector("[data-tag-add]");
    var summary = picker.querySelector("[data-tag-summary]");
    var empty = picker.querySelector("[data-tag-empty]");

    function normalize(name) {
      return name.trim().replace(/^#+/, "").replace(/\s+/g, " ").toLowerCase().slice(0, 50);
    }
    function boxes() {
      return Array.prototype.slice.call(options.querySelectorAll("input[type=checkbox]"));
    }
    function renderSummary() {
      var selected = boxes().filter(function (b) { return b.checked; });
      summary.textContent = "";
      if (!selected.length) {
        var ph = document.createElement("span");
        ph.className = "placeholder";
        ph.textContent = "태그 선택";
        summary.appendChild(ph);
      }
      selected.forEach(function (b) {
        var chip = document.createElement("span");
        chip.className = "selected-chip";
        chip.textContent = b.value;
        summary.appendChild(chip);
      });
    }
    function filter() {
      var q = normalize(input.value);
      var visible = 0;
      options.querySelectorAll(".tag-option").forEach(function (opt) {
        var match = !q || opt.querySelector("input").value.indexOf(q) !== -1;
        opt.classList.toggle("hidden", !match);
        if (match) visible++;
      });
      if (empty) empty.hidden = visible > 0 || !!q;
    }
    function addTag() {
      var parts = input.value.split(",").map(normalize).filter(Boolean);
      parts.forEach(function (name) {
        var existing = boxes().find(function (b) { return b.value === name; });
        if (existing) { existing.checked = true; return; }
        var label = document.createElement("label");
        label.className = "tag-option";
        var box = document.createElement("input");
        box.type = "checkbox";
        box.name = "tag_selected";
        box.value = name;
        box.checked = true;
        var text = document.createElement("span");
        text.textContent = name;
        label.appendChild(box);
        label.appendChild(text);
        options.insertBefore(label, empty || null);
      });
      input.value = "";
      filter();
      renderSummary();
      input.focus();
    }

    options.addEventListener("change", renderSummary);
    input.addEventListener("input", filter);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); addTag(); }
    });
    addButton.addEventListener("click", addTag);
    // 바깥을 누르면 닫는다
    document.addEventListener("click", function (e) {
      if (picker.open && !picker.contains(e.target)) picker.open = false;
    });
  }

  document.querySelectorAll("[data-tag-picker]").forEach(initTagPicker);
})();
