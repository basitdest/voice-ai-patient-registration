/* Patient dashboard: read-only view over GET /patients and /patients/:id/calls.
   All caller-supplied text is inserted with textContent, never innerHTML. */
(function () {
  "use strict";

  const state = {
    patients: [],
    selectedId: null,
  };

  const $ = (id) => document.getElementById(id);

  const statusEl = $("status");
  const listPanel = $("list-panel");
  const detailPanel = $("detail-panel");
  const rowsEl = $("patient-rows");
  const filterForm = $("filter-form");

  async function api(path) {
    const response = await fetch(path, { headers: { Accept: "application/json" } });
    let body = null;
    try {
      body = await response.json();
    } catch (err) {
      throw new Error("The server returned an unexpected response.");
    }
    if (!response.ok || body.error) {
      const error = body && body.error;
      throw new Error((error && error.message) || "Request failed (" + response.status + ").");
    }
    return body.data;
  }

  function el(tag, options, children) {
    const node = document.createElement(tag);
    if (options && options.className) node.className = options.className;
    if (options && options.text !== undefined && options.text !== null) node.textContent = options.text;
    (children || []).forEach((child) => child && node.appendChild(child));
    return node;
  }

  function formatDob(iso) {
    if (!iso) return "—";
    const parts = iso.split("-");
    if (parts.length !== 3) return iso;
    return parts[1] + "/" + parts[2] + "/" + parts[0];
  }

  function formatPhone(digits) {
    if (!digits) return "—";
    if (digits.length === 10) {
      return "(" + digits.slice(0, 3) + ") " + digits.slice(3, 6) + "-" + digits.slice(6);
    }
    return digits;
  }

  function formatTimestamp(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return date.toISOString().slice(0, 16).replace("T", " ") + " UTC";
  }

  function setStatus(message, isError) {
    statusEl.textContent = message;
    statusEl.className = isError ? "status error" : "status";
    statusEl.hidden = !message;
  }

  function renderPatients() {
    rowsEl.replaceChildren();

    if (state.patients.length === 0) {
      const cell = el("td", { className: "empty", text: "No patients match your search." });
      cell.colSpan = 6;
      rowsEl.appendChild(el("tr", {}, [cell]));
      return;
    }

    state.patients.forEach((patient) => {
      const row = el("tr", {}, [
        el("td", { text: patient.last_name + ", " + patient.first_name }),
        el("td", { text: formatDob(patient.date_of_birth) }),
        el("td", { text: patient.sex }),
        el("td", { text: formatPhone(patient.phone_number) }),
        el("td", { text: patient.city + ", " + patient.state }),
        el("td", { text: formatTimestamp(patient.updated_at) }),
      ]);
      row.dataset.id = patient.patient_id;
      if (patient.patient_id === state.selectedId) row.classList.add("selected");
      row.addEventListener("click", () => selectPatient(patient.patient_id));
      rowsEl.appendChild(row);
    });
  }

  async function loadPatients() {
    const params = new URLSearchParams();
    new FormData(filterForm).forEach((value, key) => {
      const trimmed = String(value).trim();
      if (trimmed) params.set(key, trimmed);
    });

    setStatus("Loading patients…", false);
    try {
      const data = await api("/patients" + (params.toString() ? "?" + params.toString() : ""));
      state.patients = data.patients;
      $("patient-count").textContent = data.count;
      listPanel.hidden = false;

      // Close the detail view if the selected patient is no longer in the list.
      const stillListed = state.patients.some((patient) => patient.patient_id === state.selectedId);
      if (state.selectedId && !stillListed) {
        state.selectedId = null;
        detailPanel.hidden = true;
      }
      renderPatients();

      const filtered = params.toString() !== "";
      if (data.count === 0) {
        setStatus(filtered ? "No patients match those filters." : "No patients have been registered yet.", false);
      } else {
        setStatus("", false);
      }
    } catch (err) {
      setStatus("Could not load patients: " + err.message, true);
    }
  }

  function addField(list, label, value) {
    list.appendChild(el("dt", { text: label }));
    list.appendChild(el("dd", { text: value || "—" }));
  }

  function renderCalls(calls) {
    const container = $("detail-calls");
    container.replaceChildren();

    if (calls.length === 0) {
      container.appendChild(
        el("p", { className: "hint", text: "No stored calls are linked to this patient yet. Transcripts appear shortly after a call ends." })
      );
      return;
    }

    calls.forEach((call) => {
      const meta = el("div", { className: "call-meta" }, [
        el("span", { text: "Started: " + formatTimestamp(call.started_at) }),
        el("span", { text: "Ended: " + formatTimestamp(call.ended_at) }),
        el("span", { text: "Reason: " + (call.ended_reason || "unknown") }),
      ]);

      const card = el("article", { className: "call-card" }, [meta]);
      if (call.summary) card.appendChild(el("p", { className: "call-summary", text: call.summary }));

      if (call.transcript) {
        card.appendChild(el("pre", { className: "transcript", text: call.transcript }));
      } else {
        card.appendChild(el("p", { className: "hint", text: "No transcript was included in the report." }));
      }

      if (call.recording_url && /^https?:\/\//i.test(call.recording_url)) {
        const link = el("a", { className: "recording-link", text: "Open call recording" });
        link.href = call.recording_url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        card.appendChild(link);
      }

      container.appendChild(card);
    });
  }

  async function selectPatient(patientId) {
    const patient = state.patients.find((item) => item.patient_id === patientId);
    if (!patient) return;

    state.selectedId = patientId;
    renderPatients();

    detailPanel.hidden = false;
    $("detail-name").textContent = patient.first_name + " " + patient.last_name;
    $("detail-meta").textContent = "Patient ID " + patient.patient_id;

    const fields = $("detail-fields");
    fields.replaceChildren();
    addField(fields, "First name", patient.first_name);
    addField(fields, "Last name", patient.last_name);
    addField(fields, "Date of birth", formatDob(patient.date_of_birth));
    addField(fields, "Sex", patient.sex);
    addField(fields, "Phone", formatPhone(patient.phone_number));
    addField(fields, "Email", patient.email);
    addField(fields, "Address line 1", patient.address_line_1);
    addField(fields, "Address line 2", patient.address_line_2);
    addField(fields, "City", patient.city);
    addField(fields, "State", patient.state);
    addField(fields, "ZIP code", patient.zip_code);
    addField(fields, "Insurance provider", patient.insurance_provider);
    addField(fields, "Insurance member ID", patient.insurance_member_id);
    addField(fields, "Preferred language", patient.preferred_language);
    addField(fields, "Emergency contact", patient.emergency_contact_name);
    addField(fields, "Emergency contact phone", formatPhone(patient.emergency_contact_phone));
    addField(fields, "Created", formatTimestamp(patient.created_at));
    addField(fields, "Updated", formatTimestamp(patient.updated_at));

    const callsContainer = $("detail-calls");
    callsContainer.replaceChildren(el("p", { className: "hint", text: "Loading transcripts…" }));

    try {
      const data = await api("/patients/" + encodeURIComponent(patientId) + "/calls");
      if (state.selectedId === patientId) renderCalls(data.calls);
    } catch (err) {
      if (state.selectedId === patientId) {
        callsContainer.replaceChildren(
          el("p", { className: "hint", text: "Could not load transcripts: " + err.message })
        );
      }
    }
  }

  function closeDetail() {
    state.selectedId = null;
    detailPanel.hidden = true;
    renderPatients();
  }

  filterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    loadPatients();
  });

  $("clear-button").addEventListener("click", () => {
    filterForm.reset();
    loadPatients();
  });

  $("refresh-button").addEventListener("click", async () => {
    await loadPatients();
    if (state.selectedId) selectPatient(state.selectedId);
  });

  $("close-detail").addEventListener("click", closeDetail);

  loadPatients();
})();
