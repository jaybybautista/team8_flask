/* Student Records System - small UI helpers. Pages still work if this file does not load. */
(function () {
    "use strict";

    // Confirmation dialog for forms (or single submit buttons) with data-confirm="message" data-confirm-button="label"
    const modalEl = document.getElementById("confirmModal");
    const modal = modalEl && window.bootstrap ? new bootstrap.Modal(modalEl) : null;
    let pendingForm = null;
    let pendingButton = null;

    if (modal) {
        modalEl.querySelector("[data-confirm-yes]").addEventListener("click", function () {
            const form = pendingForm;
            const button = pendingButton;
            modal.hide();
            if (form) {
                form.dataset.confirmed = "yes";
                form.requestSubmit(button);
            }
        });
        modalEl.addEventListener("hidden.bs.modal", function () { pendingForm = null; pendingButton = null; });
    }

    document.addEventListener("submit", function (event) {
        const form = event.target;
        const button = event.submitter;
        const source = button && button.dataset.confirm ? button : form;

        if (source.dataset.confirm && form.dataset.confirmed !== "yes") {
            if (modal) {
                event.preventDefault();
                pendingForm = form;
                pendingButton = button;
                modalEl.querySelector("[data-confirm-text]").textContent = source.dataset.confirm;
                modalEl.querySelector("[data-confirm-yes]").textContent = source.dataset.confirmButton || "Confirm";
                modal.show();
                return;
            }
            if (!window.confirm(source.dataset.confirm)) {
                event.preventDefault();
                return;
            }
        }

        // Prevent double submission. Runs after the browser has collected the form data.
        if (form.method === "post") {
            form.dataset.sent = "yes";
            setTimeout(function () {
                Array.from(form.elements).forEach(function (b) { if (b.type === "submit") b.disabled = true; });
            }, 0);
        }
    });

    // Re-enable buttons when the user returns with the Back button
    window.addEventListener("pageshow", function (event) {
        if (!event.persisted) return;
        document.querySelectorAll("form").forEach(function (form) {
            delete form.dataset.confirmed;
            delete form.dataset.sent;
            Array.from(form.elements).forEach(function (b) { if (b.type === "submit") b.disabled = false; });
        });
    });

    // Show / hide password
    document.querySelectorAll("input[type=password]").forEach(function (input) {
        const wrap = document.createElement("div");
        const button = document.createElement("button");
        const label = document.querySelector('label[for="' + input.id + '"]');
        const name = label ? label.textContent.trim().toLowerCase() : "password";
        wrap.className = "password-wrap";
        input.before(wrap);
        wrap.append(input, button);
        button.type = "button";
        button.textContent = "Show";
        button.setAttribute("aria-label", "Show " + name);
        button.addEventListener("click", function () {
            const show = input.type === "password";
            input.type = show ? "text" : "password";
            button.textContent = show ? "Hide" : "Show";
            button.setAttribute("aria-label", (show ? "Hide " : "Show ") + name);
        });
    });

    // On phones, tables marked table-stack become a list. Copy each heading onto its cells.
    document.querySelectorAll(".table-stack").forEach(function (table) {
        const heads = Array.from(table.tHead.rows[0].cells, function (th) { return th.dataset.label || th.textContent.trim(); });
        table.querySelectorAll("tbody tr").forEach(function (row) {
            Array.from(row.cells).forEach(function (cell, i) {
                if (cell.colSpan === 1) cell.dataset.label = heads[i];
            });
        });
        table.classList.add("is-ready");
    });

    // Tick several students and apply one change to all of them
    const bulk = document.getElementById("bulk-form");
    if (bulk) {
        const all = bulk.querySelector("[data-select-all]");
        const boxes = Array.from(bulk.elements).filter(function (el) { return el.name === "student_ids"; });
        const refresh = function () {
            const count = boxes.filter(function (b) { return b.checked; }).length;
            const choice = bulk.elements.change.selectedOptions[0];
            all.checked = count === boxes.length;
            all.indeterminate = count > 0 && count < boxes.length;
            bulk.querySelector("[type=submit]").disabled = count === 0;
            bulk.querySelector("[data-selected-count]").textContent = count ? count + " selected" : "";
            bulk.dataset.confirm = choice.textContent + " for " + count + (count === 1 ? " student?" : " students?");
        };
        all.addEventListener("change", function () {
            boxes.forEach(function (b) { b.checked = all.checked; });
            refresh();
        });
        boxes.concat(bulk.elements.change).forEach(function (el) { el.addEventListener("change", refresh); });
        window.addEventListener("pageshow", refresh);
        refresh();
    }

    // Show only the majors of the chosen program, and only the blocks of the chosen program and major
    document.querySelectorAll("form[data-blocks]").forEach(function (form) {
        const program = form.elements.program_id;
        const major = form.elements.major_id;
        const block = form.elements.block_id;
        if (!program || !major || !block) return;
        const isForm = form.dataset.blocks === "form";
        const majorField = major.closest("[data-major-field]");
        const allMajors = Array.from(major.children);
        const allBlocks = Array.from(block.children);

        const fill = function (select, nodes, matches) {
            const chosen = select.value;
            const kept = nodes.map(function (node) { return node.cloneNode(true); }).filter(function (node) {
                if (node.tagName === "OPTION") return !node.dataset.program || matches(node);
                Array.from(node.children).forEach(function (option) { if (!matches(option)) option.remove(); });
                return node.children.length > 0;
            });
            select.replaceChildren.apply(select, kept);
            select.value = chosen;
            if (select.selectedIndex < 0) select.selectedIndex = 0;
        };
        const refresh = function () {
            const inProgram = function (option) {
                return isForm || program.value ? option.dataset.program === program.value : true;
            };
            fill(major, allMajors, inProgram);
            majorField.hidden = major.options.length === 1;
            fill(block, allBlocks, function (option) {
                return inProgram(option) && (isForm || major.value ? option.dataset.major === major.value : true);
            });
            if (isForm) {
                const hasBlocks = block.options.length > 1;
                block.options[0].textContent = hasBlocks || program.value === "0" ? "Select block"
                    : majorField.hidden ? "None yet" : "Pick a major";
            }
        };
        program.addEventListener("change", refresh);
        major.addEventListener("change", refresh);
        window.addEventListener("pageshow", refresh);
        refresh();
    });

    // Warn before leaving a page with unsaved grades
    document.querySelectorAll("form[data-warn-unsaved]").forEach(function (form) {
        let changed = Boolean(document.querySelector(".is-invalid"));
        Array.from(form.elements).forEach(function (el) { el.addEventListener("input", function () { changed = true; }); });
        window.addEventListener("beforeunload", function (event) {
            if (changed && !form.dataset.sent) event.preventDefault();
        });
    });

    // Take the user straight to the first field that needs fixing
    const invalid = document.querySelector(".is-invalid");
    if (invalid) invalid.focus();

    document.querySelectorAll("[data-print]").forEach(function (button) {
        button.addEventListener("click", function () { window.print(); });
    });
})();
