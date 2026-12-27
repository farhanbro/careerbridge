/* CareerBridge BRAC - Vanilla JavaScript Interactions */

(function () {
  "use strict";

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function showToast(message, type = "info") {
    let container = document.getElementById("toast-container");
    if (!container) {
      container = document.createElement("div");
      container.id = "toast-container";
      container.className = "toast-container";
      document.body.appendChild(container);
    }
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 3600);
  }

  window.CareerBridge = {
    showToast,
    getCsrfToken,
  };

  /* 1. Tag-Based Skill Input Component */
  function initSkillTagInputs() {
    document.querySelectorAll("[data-skill-input]").forEach((wrapper) => {
      const hiddenInput = wrapper.querySelector('input[type="hidden"]');
      const textInput = wrapper.querySelector(".tag-text-input");
      const pillsContainer = wrapper.querySelector(".tag-pills-list");
      if (!hiddenInput || !textInput || !pillsContainer) return;

      let tags = [];

      function syncHidden() {
        hiddenInput.value = tags.join(", ");
      }

      function renderTags() {
        pillsContainer.innerHTML = "";
        tags.forEach((tag, idx) => {
          const pill = document.createElement("span");
          pill.className = "tag-pill";
          pill.textContent = tag;

          const removeBtn = document.createElement("button");
          removeBtn.type = "button";
          removeBtn.className = "tag-remove";
          removeBtn.setAttribute("aria-label", `Remove ${tag}`);
          removeBtn.textContent = "×";
          removeBtn.addEventListener("click", () => {
            tags.splice(idx, 1);
            renderTags();
            syncHidden();
          });

          pill.appendChild(removeBtn);
          pillsContainer.appendChild(pill);
        });
      }

      function addTag(raw) {
        raw
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean)
          .forEach((item) => {
            const exists = tags.some((t) => t.toLowerCase() === item.toLowerCase());
            if (!exists) {
              tags.push(item);
            }
          });
        renderTags();
        syncHidden();
      }

      if (hiddenInput.value.trim()) {
        addTag(hiddenInput.value);
      }

      textInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === ",") {
          e.preventDefault();
          if (textInput.value.trim()) {
            addTag(textInput.value);
            textInput.value = "";
          }
        } else if (e.key === "Backspace" && !textInput.value && tags.length > 0) {
          tags.pop();
          renderTags();
          syncHidden();
        }
      });

      textInput.addEventListener("blur", () => {
        if (textInput.value.trim()) {
          addTag(textInput.value);
          textInput.value = "";
        }
      });

      wrapper.addEventListener("click", () => textInput.focus());
    });
  }

  /* 2. Notification Bell Dropdown (GET /api/notifications, POST /api/notifications/read) */
  function initNotifications() {
    const bellBtn = document.getElementById("notif-bell-btn");
    const dropdown = document.getElementById("notif-dropdown");
    const listEl = document.getElementById("notif-list");
    const badgeEl = document.getElementById("notif-badge");
    const markAllBtn = document.getElementById("notif-mark-all");

    if (!bellBtn || !dropdown || !listEl) return;

    function updateBadge(count) {
      if (!badgeEl) return;
      badgeEl.textContent = String(count);
      if (count > 0) {
        badgeEl.classList.remove("hidden");
      } else {
        badgeEl.classList.add("hidden");
      }
    }

    async function loadNotifications() {
      listEl.innerHTML = '<div style="padding:1rem;color:#64748b;font-size:0.85rem;">Loading...</div>';
      try {
        const res = await fetch("/api/notifications", {
          headers: { Accept: "application/json" },
        });
        if (!res.ok) throw new Error("Failed to fetch notifications");
        const data = await res.json();
        updateBadge(data.unread_count || 0);

        if (!data.notifications || data.notifications.length === 0) {
          listEl.innerHTML =
            '<div style="padding:1rem;color:#64748b;font-size:0.85rem;text-align:center;">No notifications yet.</div>';
          return;
        }

        listEl.innerHTML = "";
        data.notifications.forEach((n) => {
          const item = document.createElement("div");
          item.className = `notif-item ${n.is_read ? "" : "unread"}`;
          item.innerHTML = `
            <div class="notif-item-title"></div>
            <div class="notif-item-msg"></div>
            <div class="notif-item-time"></div>
          `;
          item.querySelector(".notif-item-title").textContent = n.title;
          item.querySelector(".notif-item-msg").textContent = n.message;
          item.querySelector(".notif-item-time").textContent = n.created_at;

          item.addEventListener("click", async () => {
            if (n.is_read) return;
            await markAsRead(n.notification_id);
            item.classList.remove("unread");
          });
          listEl.appendChild(item);
        });
      } catch (err) {
        listEl.innerHTML =
          '<div style="padding:1rem;color:#b91c1c;font-size:0.85rem;">Could not load notifications.</div>';
      }
    }

    async function markAsRead(notificationId = null) {
      try {
        const payload = notificationId ? { notification_id: notificationId } : {};
        const res = await fetch("/api/notifications/read", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": getCsrfToken(),
            Accept: "application/json",
          },
          body: JSON.stringify(payload),
        });
        if (!res.ok) return;
        const data = await res.json();
        updateBadge(data.unread_count || 0);
      } catch (err) {
        // ignore network noise
      }
    }

    bellBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = !dropdown.classList.contains("open");
      dropdown.classList.toggle("open", willOpen);
      if (willOpen) {
        loadNotifications();
      }
    });

    if (markAllBtn) {
      markAllBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await markAsRead(null);
        dropdown.querySelectorAll(".notif-item.unread").forEach((el) => el.classList.remove("unread"));
      });
    }

    document.addEventListener("click", (e) => {
      if (!dropdown.contains(e.target) && !bellBtn.contains(e.target)) {
        dropdown.classList.remove("open");
      }
    });
  }

  /* 3. One-Click Apply Async Handler */
  function initApplyButtons() {
    document.querySelectorAll("[data-apply-btn]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const oppId = btn.getAttribute("data-opportunity-id");
        if (!oppId) return;
        btn.disabled = true;
        const originalText = btn.textContent;
        btn.textContent = "Applying...";

        try {
          const res = await fetch("/student/apply", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRF-Token": getCsrfToken(),
              Accept: "application/json",
            },
            body: JSON.stringify({ opportunity_id: Number(oppId) }),
          });
          const data = await res.json();
          if (!res.ok || !data.ok) {
            showToast(data.error || "Could not submit application.", "error");
            btn.disabled = false;
            btn.textContent = originalText;
            return;
          }
          btn.textContent = `Applied (${data.probability_score.toFixed(1)}% Match)`;
          btn.classList.remove("btn-primary");
          btn.classList.add("btn-outline");
          showToast(data.message || "Application submitted!", "success");
        } catch (err) {
          showToast("Network error while applying.", "error");
          btn.disabled = false;
          btn.textContent = originalText;
        }
      });
    });
  }

  /* 4. Real-Time Recruiter Stage Update */
  function initStageSelectors() {
    document.querySelectorAll("[data-stage-select]").forEach((select) => {
      select.addEventListener("change", async () => {
        const appId = select.getAttribute("data-application-id");
        const newStatus = select.value;
        const badge = document.getElementById(`status-badge-${appId}`);
        select.disabled = true;

        try {
          const res = await fetch(`/company/applicants/${appId}/status`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRF-Token": getCsrfToken(),
              Accept: "application/json",
            },
            body: JSON.stringify({ status: newStatus }),
          });
          const data = await res.json();
          if (!res.ok || !data.ok) {
            showToast(data.error || "Failed to update stage.", "error");
          } else {
            if (badge) {
              badge.textContent = data.status.replaceAll("_", " ");
              badge.className = "badge " + stageBadgeClass(data.status);
            }
            showToast(data.message || "Stage updated!", "success");
          }
        } catch (err) {
          showToast("Network error updating stage.", "error");
        } finally {
          select.disabled = false;
        }
      });
    });
  }

  function stageBadgeClass(status) {
    switch (status) {
      case "ACCEPTED":
        return "badge-success";
      case "SHORTLISTED":
      case "INTERVIEW_SCHEDULED":
        return "badge-info";
      case "REJECTED":
        return "badge-danger";
      default:
        return "badge-warning";
    }
  }

  /* 5. Student Interview Confirm / Reschedule Async Buttons */
  function initInterviewRespondButtons() {
    document.querySelectorAll("[data-interview-respond]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const ivId = btn.getAttribute("data-interview-id");
        const decision = btn.getAttribute("data-decision");
        if (!ivId || !decision) return;
        btn.disabled = true;

        try {
          const res = await fetch(`/student/interviews/${ivId}/respond`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRF-Token": getCsrfToken(),
              Accept: "application/json",
            },
            body: JSON.stringify({ confirmation_status: decision }),
          });
          const data = await res.json();
          if (!res.ok || !data.ok) {
            showToast(data.error || "Could not update confirmation.", "error");
            btn.disabled = false;
            return;
          }
          const badge = document.getElementById(`iv-badge-${ivId}`);
          if (badge) {
            badge.textContent = data.confirmation_status.replaceAll("_", " ");
            badge.className =
              "badge " +
              (data.confirmation_status === "CONFIRMED" ? "badge-success" : "badge-warning");
          }
          showToast("Interview response saved and recruiter notified!", "success");
          btn.disabled = false;
        } catch (err) {
          showToast("Network error updating interview response.", "error");
          btn.disabled = false;
        }
      });
    });
  }

  /* 6. Live Client-Side Search & Filter for Tables and Cards */
  function initLiveSearch() {
    document.querySelectorAll("[data-live-search]").forEach((input) => {
      const targetSelector = input.getAttribute("data-live-search");
      input.addEventListener("input", () => {
        const term = input.value.trim().toLowerCase();
        document.querySelectorAll(targetSelector).forEach((el) => {
          const hay = (el.getAttribute("data-search-text") || el.textContent || "").toLowerCase();
          el.classList.toggle("hidden", term !== "" && !hay.includes(term));
        });
      });
    });
  }

  /* 7. Registration Role Switcher & Client Validation */
  function initAuthForms() {
    const roleSelect = document.getElementById("register-role");
    const studentFields = document.getElementById("student-fields");
    const companyFields = document.getElementById("company-fields");
    const adminFields = document.getElementById("admin-fields");

    function toggleRoleFields() {
      if (!roleSelect) return;
      const role = roleSelect.value;
      if (studentFields) studentFields.classList.toggle("hidden", role !== "STUDENT");
      if (companyFields) companyFields.classList.toggle("hidden", role !== "COMPANY");
      if (adminFields) adminFields.classList.toggle("hidden", role !== "ADMIN");
    }

    if (roleSelect) {
      roleSelect.addEventListener("change", toggleRoleFields);
      toggleRoleFields();
    }

    const registerForm = document.getElementById("register-form");
    if (registerForm) {
      registerForm.addEventListener("submit", (e) => {
        const errorBox = document.getElementById("client-register-error");
        const email = registerForm.querySelector('[name="email"]').value.trim();
        const pass = registerForm.querySelector('[name="password"]').value;
        const confirm = registerForm.querySelector('[name="confirm_password"]').value;
        const role = roleSelect ? roleSelect.value : "STUDENT";
        let err = "";

        if (!email || !email.includes("@")) {
          err = "Please enter a valid email address.";
        } else if (pass.length < 8) {
          err = "Password must be at least 8 characters.";
        } else if (pass !== confirm) {
          err = "Password and confirmation password do not match.";
        } else if (role === "STUDENT") {
          const bracId = registerForm.querySelector('[name="brac_id"]').value.trim();
          const fullName = registerForm.querySelector('[name="student_full_name"]').value.trim();
          const dept = registerForm.querySelector('[name="department"]').value.trim();
          const cgpa = parseFloat(registerForm.querySelector('[name="cgpa"]').value || "0");
          if (!bracId || !fullName || !dept) {
            err = "BRAC ID, Full Name, and Department are required for Students.";
          } else if (Number.isNaN(cgpa) || cgpa < 0 || cgpa > 4) {
            err = "CGPA must be between 0.00 and 4.00.";
          }
        } else if (role === "COMPANY") {
          const cName = registerForm.querySelector('[name="company_name"]').value.trim();
          const ind = registerForm.querySelector('[name="industry"]').value.trim();
          if (!cName || !ind) {
            err = "Company Name and Industry are required for Company registration.";
          }
        } else if (role === "ADMIN") {
          const aName = registerForm.querySelector('[name="admin_full_name"]').value.trim();
          if (!aName) {
            err = "Full Name is required for Admin registration.";
          }
        }

        if (err) {
          e.preventDefault();
          if (errorBox) {
            errorBox.textContent = err;
            errorBox.classList.remove("hidden");
          }
        }
      });
    }

    // One-click Demo Login
    const loginForm = document.getElementById("login-form");
    if (loginForm) {
      document.querySelectorAll("[data-demo-email]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const emailInput = loginForm.querySelector('[name="email"]');
          const passInput = loginForm.querySelector('[name="password"]');
          emailInput.value = btn.getAttribute("data-demo-email") || "";
          passInput.value = btn.getAttribute("data-demo-password") || "Password123!";
          loginForm.submit();
        });
      });
    }
  }

  /* 8. Modals (Edit Opportunity / Schedule Interview) */
  function initModals() {
    document.querySelectorAll("[data-modal-close]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const modal = btn.closest(".modal-backdrop");
        if (modal) modal.classList.remove("open");
      });
    });

    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) backdrop.classList.remove("open");
      });
    });

    const editModal = document.getElementById("edit-opp-modal");
    const editForm = document.getElementById("edit-opp-form");
    if (editModal && editForm) {
      document.querySelectorAll("[data-edit-opp]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.getAttribute("data-id");
          editForm.action = `/company/opportunities/${id}/edit`;
          editForm.querySelector('[name="title"]').value = btn.getAttribute("data-title") || "";
          editForm.querySelector('[name="opp_type"]').value = btn.getAttribute("data-type") || "INTERNSHIP";
          editForm.querySelector('[name="min_cgpa"]').value = btn.getAttribute("data-min-cgpa") || "2.50";
          editForm.querySelector('[name="required_exp"]').value = btn.getAttribute("data-req-exp") || "0.0";
          editForm.querySelector('[name="deadline"]').value = btn.getAttribute("data-deadline") || "";
          editForm.querySelector('[name="opp_status"]').value = btn.getAttribute("data-status") || "OPEN";
          editForm.querySelector('[name="description"]').value = btn.getAttribute("data-description") || "";
          editForm.querySelector('[name="required_skills"]').value = btn.getAttribute("data-skills") || "";
          editModal.classList.add("open");
        });
      });
    }

    // Async Interview Schedule Form with Conflict Feedback
    document.querySelectorAll("[data-interview-form]").forEach((form) => {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const errEl = form.querySelector("[data-schedule-error]");
        if (errEl) errEl.classList.add("hidden");

        const formData = new FormData(form);
        const payload = Object.fromEntries(formData.entries());

        try {
          const res = await fetch("/company/interviews/schedule", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRF-Token": getCsrfToken(),
              Accept: "application/json",
            },
            body: JSON.stringify(payload),
          });
          const data = await res.json();
          if (!res.ok || !data.ok) {
            if (errEl) {
              errEl.textContent = data.error || "Could not schedule interview.";
              errEl.classList.remove("hidden");
            }
            showToast(data.error || "Schedule conflict detected.", "error");
            return;
          }
          showToast(data.message || "Interview scheduled!", "success");
          setTimeout(() => window.location.reload(), 650);
        } catch (err) {
          if (errEl) {
            errEl.textContent = "Network error submitting schedule.";
            errEl.classList.remove("hidden");
          }
        }
      });
    });
  }

  /* 9. Simple User-to-User Chat (send via fetch, poll every 4s, auto-scroll) */
  function initChat() {
    const box = document.getElementById("chat-messages");
    const form = document.getElementById("chat-form");
    const input = document.getElementById("chat-input");
    if (!box || !form || !input) return;

    const myId = Number(box.getAttribute("data-my-id"));
    const otherId = Number(box.getAttribute("data-other-id"));

    function scrollToBottom() {
      box.scrollTop = box.scrollHeight;
    }

    function renderMessages(messages) {
      box.innerHTML = "";
      if (!messages || messages.length === 0) {
        box.innerHTML = '<p class="chat-empty">No messages yet. Say hello to start the conversation!</p>';
        return;
      }
      messages.forEach((m) => {
        const bubble = document.createElement("div");
        bubble.className = "chat-bubble " + (m.sender_id === myId ? "sent" : "received");

        const bodyEl = document.createElement("div");
        bodyEl.className = "chat-bubble-body";
        bodyEl.textContent = m.body;

        const timeEl = document.createElement("div");
        timeEl.className = "chat-bubble-time";
        timeEl.textContent = m.sent_at;

        bubble.appendChild(bodyEl);
        bubble.appendChild(timeEl);
        box.appendChild(bubble);
      });
      scrollToBottom();
    }

    async function refreshMessages() {
      try {
        const res = await fetch(`/chat/messages/${otherId}`, {
          headers: { Accept: "application/json" },
        });
        if (!res.ok) return;
        const data = await res.json();
        if (data.ok) renderMessages(data.messages);
      } catch (err) {
        // ignore transient polling errors
      }
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = input.value.trim();
      if (!body) return;

      const res = await fetch("/chat/send", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": getCsrfToken(),
          Accept: "application/json",
        },
        body: JSON.stringify({ receiver_id: otherId, body }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showToast(data.error || "Could not send message.", "error");
        return;
      }
      input.value = "";
      await refreshMessages();
    });

    scrollToBottom();
    setInterval(refreshMessages, 4000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    initSkillTagInputs();
    initNotifications();
    initApplyButtons();
    initStageSelectors();
    initInterviewRespondButtons();
    initLiveSearch();
    initAuthForms();
    initModals();
    initChat();
  });
})();
