// Encaminha as imagens capturadas no contexto da página para a extensão.
(() => {
  if (window.__flowImagensRelay) return;
  window.__flowImagensRelay = true;
  document.addEventListener('flow-imagens-geradas', event => {
    chrome.runtime.sendMessage({ action: 'imagens', images: event.detail }).catch(() => {});
  });
  chrome.runtime.onMessage.addListener((msg, sender, responder) => {
    if (msg.action === 'configurar_prompts') {
      document.dispatchEvent(new CustomEvent('flow-definir-prompts', { detail: msg.prompts || [] }));
      responder({ ok: true });
      return;
    }
    if (msg.action !== 'obter_diagnostico') return;
    let timer;
    const receber = event => { clearTimeout(timer); responder(event.detail); };
    document.addEventListener('flow-diagnostico-retorno', receber, { once: true });
    timer = setTimeout(() => { document.removeEventListener('flow-diagnostico-retorno', receber); responder({ ativo: false, registros: [] }); }, 1500);
    document.dispatchEvent(new CustomEvent('flow-diagnostico-pedir'));
    return true;
  });
})();
