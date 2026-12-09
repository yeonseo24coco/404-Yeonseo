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

  // ---- image upload: pick, drag & drop, Ctrl+V paste, previews ----
  var ALLOWED = ["image/png", "image/jpeg", "image/gif", "image/webp"];
  var MAX_BYTES = 5 * 1024 * 1024;

  function initImageForm(form) {
    var input = form.querySelector("[data-image-input]");
    var zone = form.querySelector("[data-dropzone]");
    var previews = form.querySelector("[data-image-previews]");
    if (!input || !window.DataTransfer) return;
    var store = new DataTransfer();

    function render() {
      input.files = store.files;
      previews.textContent = "";
      Array.prototype.forEach.call(store.files, function (file, i) {
        var li = document.createElement("li");
        var img = document.createElement("img");
        img.src = URL.createObjectURL(file);
        img.alt = file.name;
        var name = document.createElement("div");
        name.className = "name";
        name.textContent = file.name;
        var del = document.createElement("button");
        del.type = "button";
        del.textContent = "✕";
        del.title = "빼기";
        del.addEventListener("click", function () { removeAt(i); });
        li.appendChild(img);
        li.appendChild(del);
        li.appendChild(name);
        previews.appendChild(li);
      });
    }
    function removeAt(index) {
      var next = new DataTransfer();
      Array.prototype.forEach.call(store.files, function (f, i) { if (i !== index) next.items.add(f); });
      store = next;
      render();
    }
    function addFiles(files) {
      Array.prototype.forEach.call(files, function (file, i) {
        if (ALLOWED.indexOf(file.type) === -1) { alert(file.name + ": png, jpg, gif, webp만 올릴 수 있어요."); return; }
        if (file.size > MAX_BYTES) { alert(file.name + ": 5MB를 넘어요."); return; }
        if (!file.name || file.name === "image.png") {
          // 붙여넣은 캡처는 이름이 없거나 같아서, 시간으로 이름을 붙인다
          var ext = file.type.split("/")[1].replace("jpeg", "jpg");
          file = new File([file], "capture-" + Date.now() + "-" + i + "." + ext, { type: file.type });
        }
        store.items.add(file);
      });
      render();
    }

    input.addEventListener("change", function () {
      var picked = Array.prototype.slice.call(input.files);
      input.files = store.files; // 고른 파일을 기존 목록에 더한다
      addFiles(picked);
    });
    ["dragenter", "dragover"].forEach(function (t) {
      zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.add("over"); });
    });
    ["dragleave", "drop"].forEach(function (t) {
      zone.addEventListener(t, function () { zone.classList.remove("over"); });
    });
    zone.addEventListener("drop", function (e) {
      e.preventDefault();
      addFiles(e.dataTransfer.files);
    });
    // 폼 어디서든 Ctrl+V로 이미지를 붙여넣으면 추가(글자 붙여넣기는 그대로)
    form.addEventListener("paste", function (e) {
      var items = (e.clipboardData && e.clipboardData.items) || [];
      var files = [];
      Array.prototype.forEach.call(items, function (it) {
        if (it.kind === "file") { var f = it.getAsFile(); if (f) files.push(f); }
      });
      if (files.length) { e.preventDefault(); addFiles(files); }
    });
  }

  document.querySelectorAll("[data-image-form]").forEach(initImageForm);

  // ---- markdown preview: close button ----
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-preview-close]")) return;
    var panel = document.getElementById("md-preview");
    if (panel) panel.textContent = "";
  });
})();

// ---- 질문 답변 노트: 글자 수·예상 시간을 쓰는 즉시 보여 주기(저장은 HTMX 자동 저장) ----
(function () {
  function update(t) {
    var card = t.closest(".q-card");
    var out = card && card.querySelector("[data-q-count]");
    if (!out) return;
    var chars = t.value.replace(/\s/g, "").length;
    var sec = Math.round(chars / 5);
    out.textContent = chars + "자 · 약 " + sec + "초" + (sec > 90 ? " · 1분 30초가 넘어요" : "");
    out.classList.toggle("long", sec > 90);
    var saved = card.querySelector(".q-saved");
    if (saved && saved.textContent.indexOf("저장됨") === 0) saved.textContent = "입력 중…";
  }
  document.addEventListener("input", function (e) {
    if (e.target.matches && e.target.matches("[data-q-answer]")) update(e.target);
  });
})();

// ---- 이력서 불릿: 내용에 맞춰 높이 자동 조절(HTMX로 다시 그린 뒤에도) ----
(function () {
  function grow(t) { t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; }
  function growAll(root) { (root || document).querySelectorAll("textarea[data-autogrow]").forEach(grow); }
  document.addEventListener("input", function (e) { if (e.target.matches && e.target.matches("textarea[data-autogrow]")) grow(e.target); });
  document.addEventListener("DOMContentLoaded", function () { growAll(); });
  document.addEventListener("htmx:afterSettle", function (e) { growAll(e.target); });
  window.addEventListener("beforeprint", function () { growAll(); });
})();
// 첫 화면 디버니: 말풍선을 돌아가며 보여 주고, 누르면 깡충, 검색창에 쓰면 귀를 쫑긋한다
(function () {
  var buddy = document.querySelector("[data-buddy]");
  if (!buddy) return;
  var say = buddy.querySelector("[data-buddy-say]");
  var pet = buddy.querySelector("[data-buddy-pet]");
  var lines = [];
  try { lines = JSON.parse(buddy.getAttribute("data-lines") || "[]"); } catch (e) { lines = []; }
  var i = 0, typingTimer = null;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function show(text) {
    say.classList.remove("in");
    void say.offsetWidth; // 애니메이션 다시 시작
    say.textContent = text;
    say.classList.add("in");
  }
  function next() {
    if (lines.length < 2) return;
    i = (i + 1) % lines.length;
    show(lines[i]);
  }
  if (!reduce) setInterval(function () { if (!buddy.classList.contains("typing")) next(); }, 7000);

  pet.addEventListener("click", function () {
    buddy.classList.remove("hop");
    void buddy.offsetWidth;
    buddy.classList.add("hop");
    next();
    if (!reduce) for (var h = 0; h < 3; h++) {
      var heart = document.createElement("span");
      heart.className = "hm-heart";
      heart.textContent = "♥";
      heart.style.setProperty("--dx", ((h - 1) * 22 + Math.round(Math.random() * 10 - 5)) + "px");
      heart.style.animationDelay = (h * 0.08) + "s";
      buddy.appendChild(heart);
      heart.addEventListener("animationend", function () { this.remove(); });
    }
  });
  buddy.addEventListener("animationend", function (ev) {
    if (ev.animationName === "buddy-hop") buddy.classList.remove("hop");
  });

  var q = document.querySelector("#home-q");
  if (q) q.addEventListener("input", function () {
    buddy.classList.add("typing");
    if (q.value.trim()) show("오, 같이 찾아볼게!");
    clearTimeout(typingTimer);
    typingTimer = setTimeout(function () {
      buddy.classList.remove("typing");
      if (q.value.trim()) show("엔터 누르면 기록·영상·소식까지 다 찾아볼게");
    }, 1200);
  });
})();

// 첫 화면: 마우스를 따라 작은 하트·별이 뿅뿅 (너무 많지 않게 간격을 두고, 동시에 최대 14개)
(function () {
  if (!document.querySelector("[data-buddy]")) return;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (window.matchMedia && !window.matchMedia("(pointer: fine)").matches) return; // 터치 화면은 끈다
  var COLORS = ["#ff5c96", "#ff9cc2", "#ffc94d", "#b9a8ff", "#8fd6ff"];
  var SHAPES = ["♥", "♥", "✦"];
  var last = 0, lx = 0, ly = 0, alive = 0;
  document.addEventListener("pointermove", function (ev) {
    var now = performance.now();
    var dx = ev.clientX - lx, dy = ev.clientY - ly;
    if (now - last < 55 || dx * dx + dy * dy < 196 || alive >= 14) return; // 55ms, 14px 이상 움직였을 때만
    if (ev.target.closest("input, textarea, [data-chat-panel]")) return; // 글 쓰는 곳에서는 안 나온다
    last = now; lx = ev.clientX; ly = ev.clientY;
    var s = document.createElement("span");
    s.className = "cursor-spark";
    s.textContent = SHAPES[Math.floor(Math.random() * SHAPES.length)];
    s.style.left = ev.clientX + "px";
    s.style.top = ev.clientY + "px";
    s.style.color = COLORS[Math.floor(Math.random() * COLORS.length)];
    s.style.setProperty("--dx", (Math.random() * 24 - 12).toFixed(0) + "px");
    s.style.fontSize = (9 + Math.random() * 7).toFixed(0) + "px";
    document.body.appendChild(s);
    alive++;
    s.addEventListener("animationend", function () { s.remove(); alive--; });
  }, { passive: true });
})();
