const DEFAULT_ROLE_LABELS = {
    assistant: "Consultor Trama",
    user: "Você",
};

/**
 * Inicializa utilitários de mensagens, encapsulando a criação e inserção de bolhas.
 * @param {Object} params
 * @param {HTMLElement} params.chatBox - container principal do chat.
 * @param {Object} [params.roleLabels] - labels exibidos no cabeçalho das mensagens.
 * @param {Object} [params.defaultOptions] - opções padrão aplicadas em cada mensagem.
 * @returns {{createMessageElements: Function, addMessage: Function}}
 */
export function initMessageModule({ chatBox, roleLabels = {}, defaultOptions = {} }) {
    if (!chatBox) {
        throw new Error("chatBox é obrigatório para inicializar o módulo de mensagens.");
    }

    const labels = { ...DEFAULT_ROLE_LABELS, ...roleLabels };
    const baseOptions = { ...defaultOptions };

    function createMessageElements(sender = "assistant", extraClasses = [], options = {}) {
        const wrapper = document.createElement("div");
        wrapper.classList.add("message", `${sender}-message`, ...extraClasses);

        const bubble = document.createElement("div");
        bubble.classList.add("message-bubble", `${sender}-bubble`);
        wrapper.appendChild(bubble);

        const mergedOptions = { ...options };
        const hideHeader = mergedOptions.hideHeader ?? sender === "user";

        if (!hideHeader) {
            const header = document.createElement("div");
            header.className = "message-header";
            header.innerText = mergedOptions.headerText || labels[sender] || "Mensagem";
            bubble.appendChild(header);
        }

        const body = document.createElement("div");
        body.className = "message-body";
        bubble.appendChild(body);

        return { wrapper, bubble, body };
    }

    function addMessage(message, sender, options = {}) {
        const safeSender = sender === "user" ? "user" : "assistant";
        const mergedOptions = { ...baseOptions, ...options };
        const extraClasses = Array.isArray(mergedOptions.extraClasses) ? mergedOptions.extraClasses : [];

        const { wrapper, body } = createMessageElements(safeSender, extraClasses, mergedOptions);
        body.innerHTML = message; // Conteúdo pode conter HTML formatado
        chatBox.appendChild(wrapper);
        chatBox.scrollTop = chatBox.scrollHeight;

        if (typeof mergedOptions.onMessageAppended === "function") {
            mergedOptions.onMessageAppended(wrapper, safeSender);
        }

        const imgs = wrapper.querySelectorAll("img");
        imgs.forEach((img) => {
            if (typeof mergedOptions.onImageClick === "function") {
                img.style.cursor = "pointer";
                img.addEventListener("click", () => mergedOptions.onImageClick(img, safeSender));
            }
        });

        return wrapper;
    }

    return {
        createMessageElements,
        addMessage,
    };
}
