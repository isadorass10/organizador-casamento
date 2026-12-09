function mudarIcone(icone, nome) {
    const uso = icone?.querySelector("use");
    if (uso) {
        uso.setAttribute("href", uso.getAttribute("href").split("#")[0] + "#" + nome);
    }
}

const senha = document.getElementById("senha");
const botaoSenha = document.getElementById("botao-senha");

botaoSenha?.addEventListener("click", () => {
    const mostrar = senha.type === "password";
    senha.type = mostrar ? "text" : "password";
    botaoSenha.setAttribute("aria-label", mostrar ? "Ocultar senha" : "Mostrar senha");
    mudarIcone(botaoSenha, mostrar ? "eye-off" : "eye");
});

const requisito = document.getElementById("requisito-senha");
if (senha && requisito) {
    senha.addEventListener("input", () => {
        const valido = senha.value.length >= 8;
        requisito.classList.toggle("text-[#52705B]", valido);
        requisito.classList.toggle("text-[#A28E84]", !valido);
        mudarIcone(requisito, valido ? "circle-check" : "circle");
    });
}

const campo = document.getElementById("token");
if (campo) {
    const codigo = new URLSearchParams(location.hash.slice(1)).get("token");
    if (location.hash) {
        history.replaceState(null, "", location.pathname + location.search);
    }
    if (codigo && /^[A-Za-z0-9_-]{43}$/.test(codigo)) {
        campo.value = codigo;
    }
    if (campo.value) {
        document.getElementById("confirmacao").hidden = false;
        document.getElementById("sem-token").hidden = true;
    }
}
