// 디버니 채팅 패널: /api/agent/chat 의 Server-Sent Events 스트림을 fetch로 읽어 화면에 그린다.
(function () {
  var panel = document.querySelector("[data-chat-panel]");
  if (!panel) return;
  var fab = document.querySelector("[data-chat-open]");
  var messages = panel.querySelector("[data-chat-messages]");
  var form = panel.querySelector("[data-chat-form]");
  var input = panel.querySelector("[data-chat-input]");
  var sendBtn = panel.querySelector("[data-chat-send]");
  var statusEl = panel.querySelector("[data-chat-status]");
  var welcome = messages.querySelector(".welcome");
  var fileInput = panel.querySelector("[data-chat-file]");
  var attachList = panel.querySelector("[data-chat-attach]");
  var IMG_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
  var IMG_MAX = 3750000, IMG_COUNT = 3;
  var pending = []; // 보낼 캡처: {file, url}
  var pendingDocs = []; // 보낼 문서(.md·.txt): {name, text, size}
  var DOC_EXT = /\.(md|markdown|txt)$/i, DOC_MAX = 400000, DOC_COUNT = 2;

  var conversationId = null;
  var mode = "chat";          // chat: 해결 도우미 / interview: 모의 면접관
  var scope = {};             // 면접 범위 {project, entryId}
  var roleEl = panel.querySelector(".chat-title .role");
  var DEFAULT_PLACEHOLDER = input.placeholder;
  var endBtn = panel.querySelector("[data-interview-end]");
  function setMode(m) {
    mode = m;
    if (endBtn) endBtn.hidden = m !== "interview";
    panel.classList.toggle("interview", m === "interview");
    if (roleEl) roleEl.textContent = m === "interview" ? "면접관" : "해결 도우미";
    input.placeholder = m === "interview" ? "답변을 입력하세요… 실제 면접처럼 말하듯이 (Enter 보내기)" : DEFAULT_PLACEHOLDER;
  }
  var busy = false;
  var loaded = false;
  var STORE_KEY = "debunny-open";

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function scrollDown() { messages.scrollTop = messages.scrollHeight; }

  // ---- 열기·닫기 ----
  function setOpen(open) {
    panel.hidden = !open;
    fab.hidden = open;
    document.body.classList.toggle("chat-open", open);
    localStorage.setItem(STORE_KEY, open ? "1" : "0");
    if (open) {
      refreshStatus();
      if (!loaded) loadLatest();
      setTimeout(function () { input.focus(); }, 50);
    }
  }
  fab.addEventListener("click", function () { setOpen(true); });
  // 검색창의 "디버니에게 묻기": 적은 말을 채팅 입력칸에 옮기고 패널을 연다(보내기는 직접)
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-ask-debunny]");
    if (!btn) return;
    var src = btn.getAttribute("data-ask-from");
    var field = src ? document.querySelector(src) : null;
    var text = field ? field.value.trim() : "";
    setOpen(true);
    if (text) input.value = "이 오류(또는 궁금한 것)를 내 기록에서 먼저 찾아 줘: " + text;
    setTimeout(function () { input.focus(); }, 60);
  });
  panel.querySelector("[data-chat-close]").addEventListener("click", function () { setOpen(false); });
  var SKIP_KEY = "debunny-closed-conversation";
  function resetConversation() {
    // 끝낸 대화는 새로고침해도 다시 불러오지 않는다
    if (conversationId) localStorage.setItem(SKIP_KEY, String(conversationId));
    conversationId = null;
    messages.textContent = "";
    messages.appendChild(welcome);
    setMode("chat");
    scope = {};
  }
  panel.querySelector("[data-chat-new]").addEventListener("click", function () {
    if (busy) return;
    resetConversation();
    input.focus();
  });

  // ---- 면접 끝내기: 면접 대화는 그대로 저장돼 있고(면접 노트에 피드백 남음), 새 해결 도우미 대화로 돌아간다 ----
  if (endBtn) endBtn.addEventListener("click", function () {
    if (busy) return;
    resetConversation();
    messages.insertBefore(el("div", "step", "면접을 끝냈어요. 피드백은 면접 노트의 '지난 모의 면접'에 남아 있어요."), welcome);
    input.focus();
  });

  // ---- 새 기록 화면의 '.md 파일로 등록': 패널을 열고 파일 고르기 ----
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-md-import]");
    if (!b || busy) return;
    e.preventDefault();
    if (mode === "interview") resetConversation();
    setOpen(true);
    if (!input.value.trim()) input.value = "이 트러블슈팅 문서에서 크리티컬한 것만 기록 초안으로 만들어줘.";
    fileInput.click();
  });
  // ---- 모의 면접 시작: 면접 노트의 버튼이나 패널 빠른 버튼(data-interview-start) ----
  function startInterview(project, entryId) {
    if (busy) return;
    setOpen(true);
    resetConversation();
    setMode("interview");
    scope = { project: project || null, entryId: entryId || null };
    loaded = true; // 지난 대화를 덮어 그리지 않게
    send("모의 면접 시작할게요.");
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-interview-start]");
    if (!b) return;
    e.preventDefault();
    var id = b.getAttribute("data-entry-id");
    startInterview(b.getAttribute("data-project"), id ? parseInt(id, 10) : null);
  });
  panel.querySelectorAll("[data-prompt]").forEach(function (b) {
    b.addEventListener("click", function () {
      input.value = b.getAttribute("data-prompt") + input.value;
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
      if ((b.hasAttribute("data-pick-image") && !pending.length) || (b.hasAttribute("data-pick-doc") && !pendingDocs.length)) fileInput.click();
    });
  });

  // ---- 캡처 첨부: 📎 고르기, Ctrl+V, 끌어다 놓기 ----
  function renderAttach() {
    attachList.textContent = "";
    attachList.hidden = !pending.length && !pendingDocs.length;
    pendingDocs.forEach(function (d, i) {
      var li = el("li", "doc");
      li.appendChild(el("span", "doc-chip", "📄 " + d.name + " · " + Math.max(1, Math.round(d.size / 1024)) + "KB"));
      var x = el("button", "remove", "✕"); x.type = "button"; x.title = "빼기";
      x.addEventListener("click", function () { pendingDocs.splice(i, 1); renderAttach(); });
      li.appendChild(x);
      attachList.appendChild(li);
    });
    pending.forEach(function (p, i) {
      var li = el("li");
      var img = el("img"); img.src = p.url; img.alt = p.file.name || "캡처";
      var x = el("button", "remove", "✕"); x.type = "button"; x.title = "빼기";
      x.addEventListener("click", function () { URL.revokeObjectURL(p.url); pending.splice(i, 1); renderAttach(); });
      li.appendChild(img); li.appendChild(x);
      attachList.appendChild(li);
    });
  }
  function addDoc(f) {
    if (pendingDocs.length >= DOC_COUNT) { addStep("문서는 한 번에 " + DOC_COUNT + "개까지예요.", "error"); return; }
    if (f.size > DOC_MAX) { addStep((f.name || "문서") + ": 400KB까지 올릴 수 있어요.", "error"); return; }
    f.text().then(function (t) {
      if (!t.trim()) { addStep(f.name + ": 빈 파일이에요.", "error"); return; }
      pendingDocs.push({ name: f.name, text: t, size: f.size });
      if (!input.value.trim()) input.value = "이 트러블슈팅 문서에서 크리티컬한 것만 기록 초안으로 만들어줘.";
      renderAttach();
      scrollDown();
    });
  }
  function addImages(files) {
    Array.prototype.forEach.call(files, function (f) {
      if (DOC_EXT.test(f.name || "") || f.type === "text/markdown" || f.type === "text/plain") { addDoc(f); return; }
      if (IMG_TYPES.indexOf(f.type) < 0) { addStep((f.name || "파일") + ": png·jpg·gif·webp만 올릴 수 있어요.", "error"); return; }
      if (f.size > IMG_MAX) { addStep((f.name || "캡처") + ": 3.7MB까지 올릴 수 있어요.", "error"); return; }
      if (pending.length >= IMG_COUNT) { addStep("캡처는 한 번에 " + IMG_COUNT + "장까지예요.", "error"); return; }
      pending.push({ file: f, url: URL.createObjectURL(f) });
    });
    renderAttach();
    scrollDown();
  }
  fileInput.addEventListener("change", function () { addImages(fileInput.files); fileInput.value = ""; input.focus(); });
  input.addEventListener("paste", function (e) {
    var files = [];
    Array.prototype.forEach.call((e.clipboardData && e.clipboardData.items) || [], function (it) {
      if (it.kind === "file") { var f = it.getAsFile(); if (f) files.push(f); }
    });
    if (files.length) { e.preventDefault(); addImages(files); }
  });
  panel.addEventListener("dragover", function (e) { e.preventDefault(); panel.classList.add("dragging"); });
  panel.addEventListener("dragleave", function (e) { if (!panel.contains(e.relatedTarget)) panel.classList.remove("dragging"); });
  panel.addEventListener("drop", function (e) {
    e.preventDefault(); panel.classList.remove("dragging");
    if (e.dataTransfer && e.dataTransfer.files.length) addImages(e.dataTransfer.files);
  });
  function uploadPending(list) {
    if (!list.length) return Promise.resolve([]);
    var fd = new FormData();
    list.forEach(function (p) { fd.append("files", p.file, p.file.name || "capture.png"); });
    return fetch("/api/agent/images", { method: "POST", credentials: "same-origin", body: fd })
      .then(function (r) {
        return r.json().then(function (j) {
          if (!r.ok) throw new Error(j.detail || "캡처를 올리지 못했어요.");
          return j.map(function (x) { return x.id; });
        });
      });
  }

  // ---- 상태(키 설정 여부, 오늘 비용) ----
  function refreshStatus() {
    fetch("/api/agent/status", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (s) {
        if (!s) return;
        if (!s.enabled) {
          statusEl.textContent = "API 키 필요";
          statusEl.classList.add("off");
          input.disabled = sendBtn.disabled = true;
          input.placeholder = ".env에 ANTHROPIC_API_KEY를 넣고 앱을 다시 시작하면 대화할 수 있어요.";
          return;
        }
        statusEl.classList.remove("off");
        statusEl.textContent = s.model + " · 오늘 $" + s.spent_today_usd.toFixed(4) + " / $" + s.daily_budget_usd.toFixed(2);
      });
  }

  // ---- 지난 대화 불러오기 ----
  function loadLatest() {
    loaded = true;
    fetch("/api/agent/conversations/latest", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || !data.conversation) return;
        if (String(data.conversation.id) === localStorage.getItem(SKIP_KEY)) return;
        conversationId = data.conversation.id;
        setMode(data.conversation.mode === "interview" ? "interview" : "chat");
        data.items.forEach(function (item) {
          if (item.role === "user") addUser(item.text, (item.image_ids || []).map(function (id) { return "/api/agent/images/" + id; }), item.documents);
          else { var b = el("div", "msg bot"); b.innerHTML = item.html; messages.appendChild(b); }
        });
        data.drafts.forEach(addDraftCard);
        (data.practices || []).forEach(addPracticeCard);
        offerSaveAll();
        scrollDown();
      });
  }

  function thumbs(urls, cls) {
    var ul = el("ul", cls);
    urls.forEach(function (u) {
      var li = el("li"), a = el("a"), img = el("img");
      a.href = u; a.target = "_blank"; a.rel = "noopener";
      img.src = u; img.alt = "캡처"; img.loading = "lazy";
      a.appendChild(img); li.appendChild(a); ul.appendChild(li);
    });
    return ul;
  }
  function addUser(text, imageUrls, docNames) {
    var m = el("div", "msg user");
    if (imageUrls && imageUrls.length) m.appendChild(thumbs(imageUrls, "msg-images"));
    (docNames || []).forEach(function (n) { m.appendChild(el("div", "msg-doc", "📄 " + n)); });
    if (text) m.appendChild(document.createTextNode(text));
    messages.appendChild(m);
  }
  function addStep(text, cls) {
    messages.appendChild(el("div", "step " + (cls || ""), text));
  }

  // ---- 모의 면접 피드백 카드 ----
  function addPracticeCard(p) {
    var card = el("div", "practice-card");
    card.appendChild(el("div", "draft-label", "피드백 · 질문 " + p.question_no + "/" + p.total + " · No." + String(p.entry_id).padStart(3, "0")));
    card.appendChild(el("div", "practice-q", p.question));
    var chips = el("div", "rubric");
    p.ratings.forEach(function (r) {
      chips.appendChild(el("span", "rate " + (r.value === "good" ? "good" : "improve"), r.label + " " + (r.value === "good" ? "좋음" : "보완")));
    });
    card.appendChild(chips);
    function list(items, cls, mark) {
      if (!items || !items.length) return;
      var ul = el("ul", cls);
      items.forEach(function (t) { ul.appendChild(el("li", null, mark + " " + t)); });
      card.appendChild(ul);
    }
    list(p.strengths, "good-list", "👍");
    list(p.improvements, "improve-list", "✎");
    messages.appendChild(card);
  }

  // ---- 초안이 2개 이상 대기 중이면 '모두 저장' 버튼 ----
  function offerSaveAll() {
    var old = messages.querySelector(".save-all");
    if (old) old.remove();
    var waiting = messages.querySelectorAll(".draft-card:not(.done) .draft-actions .button.primary");
    if (waiting.length < 2) return;
    var box = el("div", "save-all");
    var btn = el("button", "button primary", "초안 " + waiting.length + "개 모두 저장");
    btn.type = "button";
    btn.addEventListener("click", function () {
      btn.disabled = true;
      var list = Array.prototype.slice.call(messages.querySelectorAll(".draft-card:not(.done) .draft-actions .button.primary"));
      (function next(i) {
        if (i >= list.length) { box.remove(); return; }
        btn.textContent = "저장 중… " + (i + 1) + "/" + list.length;
        list[i].click();
        setTimeout(function () { next(i + 1); }, 400);
      })(0);
    });
    box.appendChild(btn);
    box.appendChild(el("span", "muted", "카드를 먼저 훑어보고, 빼고 싶은 건 [버리기]를 눌러 두세요."));
    messages.appendChild(box);
  }

  // ---- 초안 카드 ----
  function addDraftCard(d) {
    var card = el("div", "draft-card");
    card.appendChild(el("div", "draft-label", "기록 초안 #" + d.id));
    card.appendChild(el("div", "draft-title", d.title));
    var meta = el("div", "draft-meta");
    if (d.project) meta.appendChild(el("span", "project", d.project));
    (d.tags || []).forEach(function (t) { meta.appendChild(el("span", "chip", t)); });
    var resolved = d.status === "resolved";
    meta.appendChild(el("span", "status " + (resolved ? "resolved" : "unresolved"), resolved ? "해결" : "미해결"));
    card.appendChild(meta);
    [["error_message", "오류"], ["attempts", "시도"], ["cause", "원인"], ["solution", "해결"],
     ["prevention", "재발 방지"], ["lessons", "배운 점"], ["my_role", "내 역할"]].forEach(function (f) {
      if (!d[f[0]]) return;
      var row = el("div", "draft-row");
      row.appendChild(el("b", null, f[1]));
      row.appendChild(el("span", null, d[f[0]].length > 160 ? d[f[0]].slice(0, 160) + "…" : d[f[0]]));
      card.appendChild(row);
    });
    var ids = d.image_ids || [];
    if (ids.length) {
      card.appendChild(thumbs(ids.map(function (id) { return "/api/agent/images/" + id; }), "draft-images"));
      var lab = el("label", "draft-attach");
      var cb = el("input"); cb.type = "checkbox"; cb.checked = !!d.attach_images;
      cb.addEventListener("change", function () { d.attach_images = cb.checked; });
      lab.appendChild(cb);
      lab.appendChild(document.createTextNode(" 캡처 " + ids.length + "장도 기록에 첨부"));
      if (d.state === "pending") card.appendChild(lab);
    }
    var actions = el("div", "draft-actions");
    card.appendChild(actions);
    renderDraftActions(card, actions, d);
    messages.appendChild(card);
  }
  function renderDraftActions(card, actions, d) {
    actions.textContent = "";
    if (d.state === "saved") {
      var a = el("a", "button", "No." + String(d.entry_id).padStart(3, "0") + " 저장됨 →");
      a.href = "/entries/" + d.entry_id;
      actions.appendChild(a);
      card.classList.add("done");
      return;
    }
    if (d.state === "discarded") {
      actions.appendChild(el("span", "muted", "버린 초안"));
      card.classList.add("done");
      return;
    }
    var save = el("button", "button primary", "저장");
    save.type = "button";
    save.addEventListener("click", function () {
      save.disabled = true;
      var q = (d.image_ids || []).length ? "?attach_images=" + (d.attach_images ? "true" : "false") : "";
      fetch("/api/agent/drafts/" + d.id + "/save" + q, { method: "POST", credentials: "same-origin" })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { save.disabled = false; alert(res.j.detail || "저장하지 못했어요."); return; }
          d.state = "saved"; d.entry_id = res.j.entry_id;
          var att = card.querySelector(".draft-attach");
          if (att) att.remove();
          renderDraftActions(card, actions, d);
        });
    });
    var edit = el("a", "button", "고쳐서 저장");
    edit.href = "/entries/new?draft=" + d.id;
    var discard = el("button", "button ghost", "버리기");
    discard.type = "button";
    discard.addEventListener("click", function () {
      fetch("/api/agent/drafts/" + d.id + "/discard", { method: "POST", credentials: "same-origin" })
        .then(function (r) { if (r.ok) { d.state = "discarded"; renderDraftActions(card, actions, d); } });
    });
    actions.appendChild(save);
    actions.appendChild(edit);
    actions.appendChild(discard);
  }

  // ---- 보내기: SSE 스트림 읽기 ----
  function send(text) {
    if (busy || (!text.trim() && !pending.length && !pendingDocs.length)) return;
    busy = true;
    sendBtn.disabled = true;
    if (welcome.parentNode) welcome.remove();
    var sending = pending, sendingDocs = pendingDocs;
    pending = [];
    pendingDocs = [];
    renderAttach();
    addUser(text, sending.map(function (p) { return p.url; }), sendingDocs.map(function (d) { return d.name; }));
    var bubble = el("div", "msg bot streaming");
    var typing = el("span", "typing", "디버니가 생각 중…");
    bubble.appendChild(typing);
    messages.appendChild(bubble);
    scrollDown();
    var raw = "";

    function finishBubble(html) {
      bubble.classList.remove("streaming");
      if (html) bubble.innerHTML = html; // 서버가 Markdown을 안전하게 바꾼 HTML
      else if (!raw) bubble.remove();
    }
    function moveBubbleToEnd() {
      if (!raw) { messages.appendChild(bubble); }
    }

    var payload = { message: text, conversation_id: conversationId };
    if (sendingDocs.length) payload.documents = sendingDocs.map(function (d) { return { name: d.name, text: d.text }; });
    if (!conversationId && mode === "interview") {
      payload.mode = "interview";
      if (scope.entryId) payload.interview_entry_id = scope.entryId;
      else if (scope.project) payload.interview_project = scope.project;
    }
    var entryId = document.body.getAttribute("data-entry-id");
    if (entryId) payload.page_entry_id = parseInt(entryId, 10);
    if (sending.length) typing.textContent = "캡처 올리는 중…";

    uploadPending(sending).then(function (ids) {
      if (ids.length) { payload.image_ids = ids; typing.textContent = "디버니가 캡처 읽는 중…"; }
      return fetch("/api/agent/chat", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }).then(function (res) {
      if (res.status === 401) { location.href = "/login"; return; }
      if (!res.ok) {
        return res.json().then(function (j) { throw new Error(j.detail || "요청 실패"); });
      }
      var reader = res.body.getReader();
      var decoder = new TextDecoder();
      var buffer = "";
      function handle(ev) {
        if (ev.type === "conversation") conversationId = ev.id;
        else if (ev.type === "text") {
          if (typing.parentNode) typing.remove();
          raw += ev.text;
          bubble.textContent = raw;
        } else if (ev.type === "retry") { raw = ""; bubble.textContent = ""; }
        else if (ev.type === "tool") { messages.insertBefore(el("div", "step", ev.label), bubble); }
        else if (ev.type === "masked") { messages.insertBefore(el("div", "step lock", "민감정보를 가리고 보냈어요: " + ev.summary), bubble); }
        else if (ev.type === "practice") {
          if (typing.parentNode) typing.remove();
          addPracticeCard(ev.practice);
          moveBubbleToEnd();
        }
        else if (ev.type === "draft") {
          if (typing.parentNode) typing.remove();
          addDraftCard(ev.draft);
          moveBubbleToEnd();
        } else if (ev.type === "done") { finishBubble(ev.html); offerSaveAll(); }
        else if (ev.type === "error") { finishBubble(null); addStep(ev.message, "error"); }
        scrollDown();
      }
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) return;
          buffer += decoder.decode(r.value, { stream: true });
          var parts = buffer.split("\n\n");
          buffer = parts.pop();
          parts.forEach(function (p) {
            if (p.indexOf("data: ") === 0) {
              try { handle(JSON.parse(p.slice(6))); } catch (e) { /* 깨진 조각 무시 */ }
            }
          });
          return pump();
        });
      }
      return pump();
    }).catch(function (err) {
      finishBubble(null);
      addStep(err.message || "연결이 끊겼어요.", "error");
    }).finally(function () {
      if (bubble.classList.contains("streaming")) finishBubble(null);
      busy = false;
      sendBtn.disabled = false;
      refreshStatus();
      scrollDown();
    });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = input.value;
    input.value = "";
    send(text);
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });

  if (localStorage.getItem(STORE_KEY) === "1") setOpen(true);
})();
