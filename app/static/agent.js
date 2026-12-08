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

  var conversationId = null;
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
  panel.querySelector("[data-chat-close]").addEventListener("click", function () { setOpen(false); });
  panel.querySelector("[data-chat-new]").addEventListener("click", function () {
    if (busy) return;
    conversationId = null;
    messages.textContent = "";
    messages.appendChild(welcome);
    input.focus();
  });
  panel.querySelectorAll("[data-prompt]").forEach(function (b) {
    b.addEventListener("click", function () {
      input.value = b.getAttribute("data-prompt") + input.value;
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    });
  });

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
        conversationId = data.conversation.id;
        data.items.forEach(function (item) {
          if (item.role === "user") addUser(item.text);
          else { var b = el("div", "msg bot"); b.innerHTML = item.html; messages.appendChild(b); }
        });
        data.drafts.forEach(addDraftCard);
        scrollDown();
      });
  }

  function addUser(text) {
    var m = el("div", "msg user");
    m.textContent = text;
    messages.appendChild(m);
  }
  function addStep(text, cls) {
    messages.appendChild(el("div", "step " + (cls || ""), text));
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
      fetch("/api/agent/drafts/" + d.id + "/save", { method: "POST", credentials: "same-origin" })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { save.disabled = false; alert(res.j.detail || "저장하지 못했어요."); return; }
          d.state = "saved"; d.entry_id = res.j.entry_id;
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
    if (busy || !text.trim()) return;
    busy = true;
    sendBtn.disabled = true;
    if (welcome.parentNode) welcome.remove();
    addUser(text);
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
    var entryId = document.body.getAttribute("data-entry-id");
    if (entryId) payload.page_entry_id = parseInt(entryId, 10);

    fetch("/api/agent/chat", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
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
        else if (ev.type === "draft") {
          if (typing.parentNode) typing.remove();
          addDraftCard(ev.draft);
          moveBubbleToEnd();
        } else if (ev.type === "done") finishBubble(ev.html);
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
