(() => {
  const { api, toast, esc, formatTime, loadCatalog, populateSelect, getToken, setToken, clearToken } = window.EduApp;

  const ROLE = "director";
  let currentUser = null;
  let catalogCache = { classrooms: [], specialities: [] };

  const authView = document.getElementById("director-auth-view");
  const appView = document.getElementById("director-app-view");
  const navPill = document.getElementById("director-nav-pill");
  const logoutBtn = document.getElementById("director-logout-btn");

  const editStudentModal = document.getElementById("dir-edit-student-modal");
  const attendanceModal = document.getElementById("dir-attendance-modal");

  function showApp(user) {
    currentUser = user;
    authView.classList.add("hidden");
    appView.classList.remove("hidden");
    navPill.textContent = `${user.first_name} ${user.last_name} (${user.email})`;
    navPill.classList.remove("hidden");
    logoutBtn.classList.remove("hidden");
    refreshAll();
  }

  function showAuth() {
    currentUser = null;
    appView.classList.add("hidden");
    authView.classList.remove("hidden");
    navPill.classList.add("hidden");
    logoutBtn.classList.add("hidden");
  }

  document.getElementById("director-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: document.getElementById("dir-login-email").value,
          password: document.getElementById("dir-login-password").value,
          expected_role: ROLE,
        }),
      });
      setToken(ROLE, res.token);
      toast("Signed in to Director Console!", "success");
      showApp(res.user);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  logoutBtn.addEventListener("click", () => {
    clearToken(ROLE);
    showAuth();
  });

  // Tab switching
  document.querySelectorAll("[data-dir-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.dirTab;
      document.querySelectorAll("[data-dir-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      ["teachers", "students", "structure", "sessions", "settings"].forEach((t) => {
        document.getElementById(`dir-tab-${t}`).classList.toggle("hidden", t !== tab);
      });
    });
  });

  async function refreshCatalogs() {
    catalogCache = await loadCatalog();
    populateSelect(document.getElementById("dir-lic-spec"), catalogCache.specialities, "name", "name", "Any Speciality");
    populateSelect(document.getElementById("dir-st-filter-class"), catalogCache.classrooms, "name", "name", "All Classrooms");
    populateSelect(document.getElementById("dir-st-filter-spec"), catalogCache.specialities, "name", "name", "All Specialities");
    populateSelect(document.getElementById("dir-edit-st-class"), catalogCache.classrooms, "name", "name", "Select Classroom");
    populateSelect(document.getElementById("dir-edit-st-spec"), catalogCache.specialities, "name", "name", "Select Speciality");
  }

  async function refreshAll() {
    try {
      await refreshCatalogs();
      await Promise.all([
        loadOverview(),
        loadTeachers(),
        loadLicenses(),
        loadStudents(),
        loadStructure(),
        loadSessions(),
      ]);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function loadOverview() {
    const res = await api("/api/director/overview", {}, ROLE);
    const s = res.stats;
    document.getElementById("director-stats-grid").innerHTML = `
      <div class="stat-card"><div class="stat-label">Students</div><div class="stat-value">${s.total_students}</div></div>
      <div class="stat-card"><div class="stat-label">Licensed Teachers</div><div class="stat-value">${s.licensed_teachers} / ${s.total_teachers}</div></div>
      <div class="stat-card"><div class="stat-label">Pending Licenses</div><div class="stat-value">${s.pending_teachers}</div></div>
      <div class="stat-card"><div class="stat-label">Live Streams Now</div><div class="stat-value" style="color:var(--danger);">${s.live_sessions}</div></div>
      <div class="stat-card"><div class="stat-label">Available Keys</div><div class="stat-value">${s.available_licenses}</div></div>
      <div class="stat-card"><div class="stat-label">Classrooms / Spec</div><div class="stat-value">${s.total_classrooms} / ${s.total_specialities}</div></div>
    `;
  }

  // Teachers & Licenses
  document.getElementById("dir-create-license-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const payload = {
        count: Number(document.getElementById("dir-lic-count").value || 1),
        speciality: document.getElementById("dir-lic-spec").value,
        expires_at: document.getElementById("dir-lic-exp").value || null,
        note: document.getElementById("dir-lic-note").value,
      };
      const res = await api("/api/director/licenses", { method: "POST", body: JSON.stringify(payload) }, ROLE);
      const keys = (res.licenses || []).map((l) => l.license_key).join(", ");
      toast(`Generated ${res.licenses.length} license key(s): ${keys}`, "success");
      e.target.reset();
      document.getElementById("dir-lic-count").value = 1;
      await Promise.all([loadOverview(), loadLicenses()]);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("dir-refresh-teachers").addEventListener("click", () => {
    loadTeachers();
    loadLicenses();
    loadOverview();
  });

  async function loadTeachers() {
    const res = await api("/api/director/teachers", {}, ROLE);
    const tbody = document.getElementById("dir-teachers-tbody");
    const teachers = res.teachers || [];
    if (!teachers.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted">No teachers registered yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = teachers
      .map((t) => {
        const licBadge =
          t.license_status === "active"
            ? `<span class="pill pill-success">Active</span>`
            : t.license_status === "pending"
            ? `<span class="pill pill-warning">Pending</span>`
            : `<span class="pill pill-danger">Revoked</span>`;
        const acctBadge = t.is_active ? "" : ` <span class="pill pill-danger">Suspended</span>`;
        return `
          <tr>
            <td><strong>${esc(t.first_name)} ${esc(t.last_name)}</strong>${acctBadge}</td>
            <td>${esc(t.email)}</td>
            <td>${esc(t.speciality)}</td>
            <td>${licBadge}</td>
            <td class="mono">${esc(t.license_key || "—")}</td>
            <td>${t.live_sessions} live / ${t.total_sessions} total</td>
            <td>
              <div style="display:flex; gap:0.4rem; flex-wrap:wrap;">
                ${
                  t.license_status !== "active"
                    ? `<button class="btn btn-success btn-sm tc-lic-btn" data-id="${t.id}" data-act="activate">Activate License</button>`
                    : `<button class="btn btn-danger btn-sm tc-lic-btn" data-id="${t.id}" data-act="revoke">Revoke License</button>`
                }
                <button class="btn btn-secondary btn-sm tc-susp-btn" data-id="${t.id}" data-active="${t.is_active ? 1 : 0}">
                  ${t.is_active ? "Suspend" : "Unsuspend"}
                </button>
                <button class="btn btn-danger btn-sm tc-del-btn" data-id="${t.id}">Delete</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".tc-lic-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(
            `/api/director/teachers/${btn.dataset.id}/license`,
            { method: "POST", body: JSON.stringify({ action: btn.dataset.act }) },
            ROLE
          );
          toast(`Teacher license ${btn.dataset.act}d.`, "success");
          await Promise.all([loadOverview(), loadTeachers(), loadLicenses(), loadSessions()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".tc-susp-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const nextActive = btn.dataset.active !== "1";
        try {
          await api(
            `/api/director/teachers/${btn.dataset.id}`,
            { method: "PATCH", body: JSON.stringify({ is_active: nextActive }) },
            ROLE
          );
          toast(nextActive ? "Teacher reactivated." : "Teacher suspended.", "info");
          loadTeachers();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".tc-del-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this teacher account and all their sessions?")) return;
        try {
          await api(`/api/director/teachers/${btn.dataset.id}`, { method: "DELETE" }, ROLE);
          toast("Teacher deleted.", "info");
          await Promise.all([loadOverview(), loadTeachers(), loadLicenses(), loadSessions()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  async function loadLicenses() {
    const res = await api("/api/director/licenses", {}, ROLE);
    const tbody = document.getElementById("dir-licenses-tbody");
    const licenses = res.licenses || [];
    if (!licenses.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted">No license keys generated yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = licenses
      .map((l) => {
        const pill =
          l.status === "available"
            ? `<span class="pill pill-accent">Available</span>`
            : l.status === "assigned"
            ? `<span class="pill pill-success">Assigned</span>`
            : `<span class="pill pill-danger">Revoked</span>`;
        const teacherText = l.teacher_first_name ? `${l.teacher_first_name} ${l.teacher_last_name} (${l.teacher_email})` : "—";
        return `
          <tr>
            <td class="mono">
              ${esc(l.license_key)}
              <button class="btn btn-secondary btn-sm copy-key-btn" data-key="${esc(l.license_key)}" style="margin-left:0.35rem;">Copy</button>
            </td>
            <td>${esc(l.speciality || "Any")}</td>
            <td>${pill}</td>
            <td>${esc(teacherText)}</td>
            <td>${esc(l.expires_at || "Never")}</td>
            <td>${esc(l.note || "—")}</td>
            <td>
              ${
                l.status !== "revoked"
                  ? `<button class="btn btn-danger btn-sm rev-lic-btn" data-id="${l.id}">Revoke</button>`
                  : `<span class="muted">—</span>`
              }
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".copy-key-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(btn.dataset.key);
          toast(`Copied ${btn.dataset.key}`, "success");
        } catch {
          toast(btn.dataset.key, "info");
        }
      });
    });

    tbody.querySelectorAll(".rev-lic-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/director/licenses/${btn.dataset.id}/revoke`, { method: "POST" }, ROLE);
          toast("License revoked.", "info");
          await Promise.all([loadOverview(), loadLicenses(), loadTeachers(), loadSessions()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  // Students
  document.getElementById("dir-st-search-btn").addEventListener("click", loadStudents);

  async function loadStudents() {
    const q = encodeURIComponent(document.getElementById("dir-st-search").value.trim());
    const cls = encodeURIComponent(document.getElementById("dir-st-filter-class").value);
    const spec = encodeURIComponent(document.getElementById("dir-st-filter-spec").value);
    const res = await api(`/api/director/students?q=${q}&classroom=${cls}&speciality=${spec}`, {}, ROLE);
    const tbody = document.getElementById("dir-students-tbody");
    const students = res.students || [];
    if (!students.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="muted">No matching students found.</td></tr>`;
      return;
    }
    tbody.innerHTML = students
      .map((s) => {
        const statusPill = s.is_active
          ? `<span class="pill pill-success">Active</span>`
          : `<span class="pill pill-danger">Suspended</span>`;
        return `
          <tr>
            <td><strong>${esc(s.last_name)}</strong></td>
            <td>${esc(s.first_name)}</td>
            <td>${esc(s.classroom)}</td>
            <td>${esc(s.speciality)}</td>
            <td>${esc(s.date_of_birth)}</td>
            <td>${esc(s.place_of_birth)}</td>
            <td>${esc(s.email)}</td>
            <td>${statusPill}</td>
            <td>
              <div style="display:flex; gap:0.35rem; flex-wrap:wrap;">
                <button class="btn btn-secondary btn-sm st-edit-btn" data-id="${s.id}">Edit</button>
                <button class="btn btn-secondary btn-sm st-susp-btn" data-id="${s.id}" data-active="${s.is_active ? 1 : 0}">
                  ${s.is_active ? "Suspend" : "Activate"}
                </button>
                <button class="btn btn-danger btn-sm st-del-btn" data-id="${s.id}">Delete</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".st-edit-btn").forEach((btn) => {
      const st = students.find((x) => x.id === Number(btn.dataset.id));
      btn.addEventListener("click", () => openEditStudentModal(st));
    });

    tbody.querySelectorAll(".st-susp-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const nextActive = btn.dataset.active !== "1";
        try {
          await api(
            `/api/director/students/${btn.dataset.id}`,
            { method: "PATCH", body: JSON.stringify({ is_active: nextActive }) },
            ROLE
          );
          toast(nextActive ? "Student activated." : "Student suspended.", "info");
          loadStudents();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".st-del-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this student account?")) return;
        try {
          await api(`/api/director/students/${btn.dataset.id}`, { method: "DELETE" }, ROLE);
          toast("Student deleted.", "info");
          await Promise.all([loadOverview(), loadStudents()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function openEditStudentModal(st) {
    document.getElementById("dir-edit-st-id").value = st.id;
    document.getElementById("dir-edit-st-last").value = st.last_name;
    document.getElementById("dir-edit-st-first").value = st.first_name;
    document.getElementById("dir-edit-st-class").value = st.classroom;
    document.getElementById("dir-edit-st-spec").value = st.speciality;
    document.getElementById("dir-edit-st-dob").value = st.date_of_birth;
    document.getElementById("dir-edit-st-pob").value = st.place_of_birth;
    editStudentModal.classList.remove("hidden");
  }

  document.getElementById("dir-close-edit-student").addEventListener("click", () => editStudentModal.classList.add("hidden"));
  document.getElementById("dir-cancel-edit-student").addEventListener("click", () => editStudentModal.classList.add("hidden"));

  document.getElementById("dir-edit-student-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("dir-edit-st-id").value;
    try {
      await api(
        `/api/director/students/${id}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            last_name: document.getElementById("dir-edit-st-last").value,
            first_name: document.getElementById("dir-edit-st-first").value,
            classroom: document.getElementById("dir-edit-st-class").value,
            speciality: document.getElementById("dir-edit-st-spec").value,
            date_of_birth: document.getElementById("dir-edit-st-dob").value,
            place_of_birth: document.getElementById("dir-edit-st-pob").value,
          }),
        },
        ROLE
      );
      editStudentModal.classList.add("hidden");
      toast("Student record updated!", "success");
      loadStudents();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Classrooms & Specialities
  async function loadStructure() {
    const [clsRes, specRes] = await Promise.all([
      api("/api/director/classrooms", {}, ROLE),
      api("/api/director/specialities", {}, ROLE),
    ]);

    const clsList = document.getElementById("dir-classrooms-list");
    clsList.innerHTML = (clsRes.classrooms || [])
      .map(
        (c) => `
      <div class="item-row">
        <div>
          <strong>${esc(c.name)}</strong> ${c.level ? `<span class="pill">${esc(c.level)}</span>` : ""}
          <div class="muted" style="font-size:0.8rem;">${esc(c.description || "")}</div>
        </div>
        <button class="btn btn-danger btn-sm del-cls-btn" data-id="${c.id}">Delete</button>
      </div>
    `
      )
      .join("");

    clsList.querySelectorAll(".del-cls-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/director/classrooms/${btn.dataset.id}`, { method: "DELETE" }, ROLE);
          toast("Classroom deleted.", "info");
          await Promise.all([refreshCatalogs(), loadStructure(), loadOverview()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    const specList = document.getElementById("dir-specialities-list");
    specList.innerHTML = (specRes.specialities || [])
      .map(
        (s) => `
      <div class="item-row">
        <div>
          <strong>${esc(s.name)}</strong>
          <div class="muted" style="font-size:0.8rem;">${esc(s.description || "")}</div>
        </div>
        <button class="btn btn-danger btn-sm del-spec-btn" data-id="${s.id}">Delete</button>
      </div>
    `
      )
      .join("");

    specList.querySelectorAll(".del-spec-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/director/specialities/${btn.dataset.id}`, { method: "DELETE" }, ROLE);
          toast("Speciality deleted.", "info");
          await Promise.all([refreshCatalogs(), loadStructure(), loadOverview()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  document.getElementById("dir-add-classroom-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(
        "/api/director/classrooms",
        {
          method: "POST",
          body: JSON.stringify({
            name: document.getElementById("dir-cls-name").value,
            level: document.getElementById("dir-cls-level").value,
            description: document.getElementById("dir-cls-desc").value,
          }),
        },
        ROLE
      );
      e.target.reset();
      toast("Classroom added!", "success");
      await Promise.all([refreshCatalogs(), loadStructure(), loadOverview()]);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("dir-add-speciality-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(
        "/api/director/specialities",
        {
          method: "POST",
          body: JSON.stringify({
            name: document.getElementById("dir-spec-name").value,
            description: document.getElementById("dir-spec-desc").value,
          }),
        },
        ROLE
      );
      e.target.reset();
      toast("Speciality added!", "success");
      await Promise.all([refreshCatalogs(), loadStructure(), loadOverview()]);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Sessions
  document.getElementById("dir-refresh-sessions").addEventListener("click", () => {
    loadSessions();
    loadOverview();
  });

  async function loadSessions() {
    const res = await api("/api/director/sessions", {}, ROLE);
    const tbody = document.getElementById("dir-sessions-tbody");
    const sessions = res.sessions || [];
    if (!sessions.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted">No sessions created yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = sessions
      .map((s) => {
        const badge =
          s.status === "live"
            ? `<span class="pill pill-live">LIVE</span>`
            : s.status === "scheduled"
            ? `<span class="pill pill-warning">Scheduled</span>`
            : `<span class="pill">Ended</span>`;
        return `
          <tr>
            <td><strong>${esc(s.title)}</strong></td>
            <td>${esc(s.teacher_name)}</td>
            <td>${esc(s.classroom)}</td>
            <td>${esc(s.speciality)}</td>
            <td>${badge}</td>
            <td>${s.viewer_count} watching / ${s.attendance_count} attended</td>
            <td>
              <div style="display:flex; gap:0.4rem; flex-wrap:wrap;">
                <button class="btn btn-secondary btn-sm sess-att-btn" data-id="${s.id}" data-title="${esc(s.title)}">Attendance</button>
                ${
                  s.status === "live"
                    ? `<button class="btn btn-danger btn-sm sess-end-btn" data-id="${s.id}">Force End</button>`
                    : ""
                }
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".sess-att-btn").forEach((btn) => {
      btn.addEventListener("click", () => openAttendanceModal(Number(btn.dataset.id), btn.dataset.title));
    });

    tbody.querySelectorAll(".sess-end-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Force-end this live session?")) return;
        try {
          await api(`/api/director/sessions/${btn.dataset.id}/force-end`, { method: "POST" }, ROLE);
          toast("Live session ended.", "info");
          await Promise.all([loadOverview(), loadSessions()]);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  async function openAttendanceModal(sessionId, title) {
    document.getElementById("dir-att-title").textContent = `Attendance — ${title}`;
    const body = document.getElementById("dir-att-body");
    body.innerHTML = `<div class="muted">Loading...</div>`;
    attendanceModal.classList.remove("hidden");
    try {
      const res = await api(`/api/director/sessions/${sessionId}/attendance`, {}, ROLE);
      const rows = res.attendance || [];
      if (!rows.length) {
        body.innerHTML = `<div class="muted">No students have joined this session.</div>`;
        return;
      }
      body.innerHTML = rows
        .map(
          (r) => `
        <div class="item-row">
          <div>
            <strong>${esc(r.first_name)} ${esc(r.last_name)}</strong>
            <div class="muted" style="font-size:0.8rem;">${esc(r.classroom || "-")} • ${esc(r.speciality || "-")}</div>
          </div>
          <span class="muted" style="font-size:0.78rem;">Joined ${formatTime(r.joined_at)}</span>
        </div>
      `
        )
        .join("");
    } catch (err) {
      body.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  }

  document.getElementById("dir-close-att").addEventListener("click", () => attendanceModal.classList.add("hidden"));

  // Director password change
  document.getElementById("dir-change-pw-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(
        "/api/auth/change-password",
        {
          method: "POST",
          body: JSON.stringify({
            current_password: document.getElementById("dir-cur-pw").value,
            new_password: document.getElementById("dir-new-pw").value,
          }),
        },
        ROLE
      );
      e.target.reset();
      toast("Director password updated!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  async function bootstrap() {
    const token = getToken(ROLE);
    if (!token) {
      showAuth();
      return;
    }
    try {
      const res = await api("/api/auth/me", {}, ROLE);
      if (res.user.role !== ROLE) throw new Error("Wrong role");
      showApp(res.user);
    } catch {
      clearToken(ROLE);
      showAuth();
    }
  }

  bootstrap();
})();
