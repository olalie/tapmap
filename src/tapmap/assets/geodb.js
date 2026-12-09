/* GeoDB operation progress text, shown on click before the server state arrives. */
document.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-progress]");

    if (!button) {
        return;
    }

    const status = document.getElementById("geodb-status-text");

    if (!status) {
        return;
    }

    status.textContent = button.dataset.progress;
    status.classList.remove("mx-status__value--error");
    status.classList.add("geodb-running");
});
