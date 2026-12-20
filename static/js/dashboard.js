const POLL_INTERVAL_MS = 2000;

const pidInput = document.getElementById("pid-filter");
const clearPidBtn = document.getElementById("clear-pid-btn");
let networkHistoryCursor = null;
let networkHistoryLoading = false;

function formatTime(isoString) {
    if (!isoString) return "-";
    const d = new Date(isoString);
    return Number.isNaN(d.getTime()) ? isoString : d.toLocaleTimeString();
}

function escapeHtml(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function filterByPid(pid) {
    if (pid === null || pid === undefined) return;
    pidInput.value = pid;
    refreshDashboard();
}

clearPidBtn.addEventListener("click", () => {
    pidInput.value = "";
    refreshDashboard();
});

pidInput.addEventListener("input", () => {
    refreshDashboard();
});

async function updateStatus() {
    const badge = document.getElementById("status-badge");
    const queueBadge = document.getElementById("queue-badge");
    try {
        const res = await fetch("/api/status");
        const data = await res.json();
        badge.textContent = data.monitors_running ? "Monitors Active" : "Monitors Stopped";
        badge.className = data.monitors_running ? "badge badge-ok" : "badge badge-warn";
        queueBadge.textContent = `Queue: ${data.input_queue_size}`;
    } catch {
        badge.textContent = "Disconnected";
        badge.className = "badge badge-warn";
    }
}

async function updateInputEvents() {
    const pidVal = pidInput.value.trim();
    const url = pidVal ? `/api/input?limit=50&pid=${encodeURIComponent(pidVal)}` : "/api/input?limit=50";
    const res = await fetch(url);
    const rows = await res.json();

    document.getElementById("input-count").textContent = rows.length;
    const tbody = document.getElementById("input-tbody");

    tbody.innerHTML = rows
        .map(
            (r) => `
            <tr>
                <td>${escapeHtml(formatTime(r.timestamp))}</td>
                <td>${
                    r.pid
                        ? `<span class="pid-link" onclick="filterByPid(${r.pid})">${r.pid}</span>`
                        : "-"
                }</td>
                <td>${escapeHtml(r.device)}</td>
                <td>${escapeHtml(r.event_type)}</td>
                <td>${escapeHtml(r.detail)}</td>
            </tr>`
        )
        .join("");
}

async function updateNetworkEvents() {
    const res = await fetch("/api/network?limit=50");
    const rows = await res.json();

    document.getElementById("network-count").textContent = rows.length;
    const domainHits = rows.filter((r) => r.domain).length;
    document.getElementById("domain-alert-count").textContent = domainHits;

    const tbody = document.getElementById("network-tbody");
    tbody.innerHTML = rows
        .map(
            (r) => `
            <tr>
                <td>${escapeHtml(formatTime(r.timestamp))}</td>
                <td>${escapeHtml(r.protocol)}</td>
                <td>${escapeHtml(r.source_ip)} &rarr; ${escapeHtml(r.destination_ip)}</td>
                <td class="${r.domain ? "domain-hit" : ""}">${escapeHtml(r.domain || "-")}</td>
                <td>${escapeHtml(r.packet_size)}</td>
            </tr>`
        )
        .join("");
        if (networkHistoryCursor === null && rows.length > 0) {
    networkHistoryCursor = rows[rows.length - 1].id;

    document.getElementById("load-network-older").disabled = false;
}
}

async function loadOlderNetworkEvents() {
    if (networkHistoryLoading || networkHistoryCursor === null) return;

    networkHistoryLoading = true;

    try {
        const res = await fetch(
            `/api/network?limit=50&before_id=${networkHistoryCursor}`
        );

        if (!res.ok) {
            throw new Error("Failed to load older network records");
        }

        const rows = await res.json();

        if (rows.length === 0) {
            document.getElementById("load-network-older").disabled = true;
            document.getElementById("load-network-older").textContent = "No older records";
            return;
        }

        const tbody = document.getElementById("network-history-tbody");

        tbody.insertAdjacentHTML(
            "beforeend",
            rows.map(r => `
                <tr>
                    <td>${escapeHtml(formatTime(r.timestamp))}</td>
                    <td>${escapeHtml(r.protocol)}</td>
                    <td>${escapeHtml(r.source_ip)} &rarr; ${escapeHtml(r.destination_ip)}</td>
                    <td>${escapeHtml(r.domain || "-")}</td>
                    <td>${escapeHtml(r.packet_size)}</td>
                </tr>
            `).join("")
        );

        networkHistoryCursor = rows[rows.length - 1].id;

    } catch (error) {
        console.error(error);
    } finally {
        networkHistoryLoading = false;
    }
}
document
    .getElementById("load-network-older")
    .addEventListener("click", loadOlderNetworkEvents);


async function updateSystemEvents() {
    const res = await fetch("/api/system?limit=50");
    const rows = await res.json();

    document.getElementById("system-count").textContent = rows.length;
    const tbody = document.getElementById("system-tbody");

    tbody.innerHTML = rows
        .map(
            (r) => `
            <tr>
                <td>${escapeHtml(formatTime(r.timestamp))}</td>
                <td>${
                    r.pid
                        ? `<span class="pid-link" onclick="filterByPid(${r.pid})">${r.pid}</span>`
                        : "-"
                }</td>
                <td>${escapeHtml(r.process_name)}</td>
                <td>${Number(r.cpu_percent ?? 0).toFixed(1)}%</td>
                <td>${Number(r.memory_percent ?? 0).toFixed(1)}%</td>
            </tr>`
        )
        .join("");
}

async function refreshDashboard() {
    await Promise.allSettled([
        updateStatus(),
        updateInputEvents(),
        updateNetworkEvents(),
        updateSystemEvents(),
    ]);
}

refreshDashboard();
setInterval(refreshDashboard, POLL_INTERVAL_MS);