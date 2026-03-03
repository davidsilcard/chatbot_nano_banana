/**
 * Inicializa o indicador de digitação (loader + cronômetro) do consultor.
 * @param {Object} params
 * @param {HTMLElement} params.chatBox
 * @param {Function} params.createMessageElements
 * @param {string} [params.labelText]
 * @returns {{showTypingIndicator: Function, hideTypingIndicator: Function}}
 */
export function initTypingIndicator({ chatBox, createMessageElements, labelText }) {
    if (!chatBox) {
        throw new Error("chatBox é obrigatório para inicializar o indicador de digitação.");
    }
    if (typeof createMessageElements !== "function") {
        throw new Error("createMessageElements deve ser uma função.");
    }

    const text = labelText || "O vendedor está pesquisando a melhor resposta...";

    let typingIndicatorElement = null;
    let typingTimerElement = null;
    let typingIntervalId = null;
    let typingStartedAt = null;
    let pendingAgentRequests = 0;

    function formatDurationSeconds(totalSeconds) {
        const minutes = Math.floor(totalSeconds / 60);
        const seconds = totalSeconds % 60;
        if (minutes > 0) {
            return `${minutes}m ${seconds.toString().padStart(2, "0")}s`;
        }
        return `${seconds.toString().padStart(2, "0")}s`;
    }

    function updateTypingTimer() {
        if (!typingTimerElement || !typingStartedAt) {
            return;
        }
        const elapsedMs = Date.now() - typingStartedAt;
        const elapsedSeconds = Math.max(0, Math.round(elapsedMs / 1000));
        typingTimerElement.innerText = `tempo de resposta: ${formatDurationSeconds(elapsedSeconds)}`;
    }

    function showTypingIndicator() {
        pendingAgentRequests += 1;
        if (typingIndicatorElement) {
            return typingIndicatorElement;
        }

        const { wrapper, body } = createMessageElements("assistant", ["typing-message"], {});
        typingIndicatorElement = wrapper;
        typingIndicatorElement.setAttribute("data-typing", "true");

        const typingWrapper = document.createElement("div");
        typingWrapper.className = "typing-wrapper";

        const indicator = document.createElement("div");
        indicator.className = "typing-indicator";
        for (let i = 0; i < 3; i += 1) {
            const dot = document.createElement("span");
            indicator.appendChild(dot);
        }

        const label = document.createElement("span");
        label.className = "typing-label";
        label.innerText = text;

        typingTimerElement = document.createElement("span");
        typingTimerElement.className = "typing-timer";
        typingTimerElement.innerText = "tempo de resposta: 00s";

        typingWrapper.appendChild(indicator);
        typingWrapper.appendChild(label);
        typingWrapper.appendChild(typingTimerElement);
        body.appendChild(typingWrapper);

        chatBox.appendChild(typingIndicatorElement);
        chatBox.scrollTop = chatBox.scrollHeight;

        typingStartedAt = Date.now();
        typingIntervalId = window.setInterval(updateTypingTimer, 1000);
        updateTypingTimer();

        return typingIndicatorElement;
    }

    function hideTypingIndicator() {
        pendingAgentRequests = Math.max(pendingAgentRequests - 1, 0);
        if (!typingIndicatorElement || pendingAgentRequests > 0) {
            return;
        }

        typingIndicatorElement.remove();
        typingIndicatorElement = null;
        typingTimerElement = null;
        typingStartedAt = null;
        if (typingIntervalId) {
            window.clearInterval(typingIntervalId);
            typingIntervalId = null;
        }
    }

    return {
        showTypingIndicator,
        hideTypingIndicator,
    };
}
