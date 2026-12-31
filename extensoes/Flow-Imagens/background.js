// ---------- Painel só nas guias do Flow ----------
// O painel fica desligado em todas as guias e é ligado só nas guias do Flow.
// Assim ele aparece quando você está no Flow e some no Envato, YouTube etc.
const ehFlow = url => /^https:\/\/(flow\.google(\.com)?|labs\.google)\//i.test(url || '') && (/flow/i.test(url || ''));
const abasFlow = new Map(); // tabId -> url
chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch(console.error);
chrome.sidePanel.setOptions({ enabled: false }).catch(() => {});
function ajustarPainel(tabId, url) {
  if (ehFlow(url)) { abasFlow.set(tabId, url); chrome.sidePanel.setOptions({ tabId, path: 'panel.html', enabled: true }).catch(() => {}); }
  else { abasFlow.delete(tabId); chrome.sidePanel.setOptions({ tabId, enabled: false }).catch(() => {}); }
}
chrome.tabs.query({}).then(abas => abas.forEach(a => ajustarPainel(a.id, a.url))).catch(() => {});
chrome.tabs.onUpdated.addListener((tabId, info, aba) => { if (info.url || info.status === 'complete') ajustarPainel(tabId, aba.url); });
chrome.tabs.onRemoved.addListener(tabId => abasFlow.delete(tabId));
chrome.action.onClicked.addListener(tab => {
  // sidePanel.open precisa ser chamado direto no clique, sem esperar nada antes.
  let alvo = ehFlow(tab.url) ? tab.id : null;
  if (alvo == null) {
    const lista = [...abasFlow.entries()];
    alvo = (lista.find(([, url]) => /\/project\//i.test(url)) || lista[0] || [])[0] ?? null;
  }
  if (alvo != null) {
    chrome.sidePanel.setOptions({ tabId: alvo, path: 'panel.html', enabled: true }).catch(() => {});
    chrome.sidePanel.open({ tabId: alvo }).catch(console.error);
    chrome.tabs.get(alvo).then(a => { chrome.windows.update(a.windowId, { focused: true }); chrome.tabs.update(alvo, { active: true });
      if (!/\/project\//i.test(a.url || '')) abrirProjeto(alvo).catch(() => {}); }).catch(() => {});
  } else {
    // Nenhum Flow aberto: abre o Flow; clique no ícone de novo para abrir o painel lá.
    chrome.tabs.create({ url: 'https://flow.google.com/' }).then(nova => abrirProjeto(nova.id)).catch(e => { estado.message = 'Não foi possível abrir o Flow: ' + e.message; avisar(); });
  }
});
let estado = { running: false, paused: false, prompts: [], message: '', settings: {}, tabId: null, token: 0 };
const vistos = new Set();
const downloadsEmAndamento = new Map();
const nomesDeDownload = new Map();
const projetosEmAbertura = new Set();
const esperar = ms => new Promise(resolve => setTimeout(resolve, ms));
const normalizar = texto => String(texto || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/\s+/g, ' ').trim();

// ---------- Segundo plano: debugger fica anexado durante a fila inteira ----------
// Com o debugger anexado, o Flow é tratado como aba em foco e ativa, mesmo atrás
// de outras guias. Por isso a barra "está depurando este navegador" fica visível
// enquanto a fila roda; ela some sozinha quando a fila termina.
let sessaoDebug = null;
async function garantirDebugger(tabId) {
  if (sessaoDebug === tabId) return;
  if (sessaoDebug != null) await soltarDebugger();
  try { await chrome.debugger.attach({ tabId }, '1.3'); }
  catch (e) { if (!/already attached/i.test(e.message || '')) throw e; }
  sessaoDebug = tabId;
  await esperar(400);
  const alvo = { tabId };
  await chrome.debugger.sendCommand(alvo, 'Emulation.setFocusEmulationEnabled', { enabled: true }).catch(() => {});
  await chrome.debugger.sendCommand(alvo, 'Page.enable').catch(() => {});
  await chrome.debugger.sendCommand(alvo, 'Page.setWebLifecycleState', { state: 'active' }).catch(() => {});
}
async function soltarDebugger() {
  if (sessaoDebug == null) return;
  const tabId = sessaoDebug; sessaoDebug = null;
  await chrome.debugger.detach({ tabId }).catch(() => {});
}
chrome.debugger.onDetach.addListener(origem => { if (origem.tabId === sessaoDebug) sessaoDebug = null; });

// ---------- Mantém o service worker vivo e guarda a fila ----------
// O Chrome desliga o service worker parado; o alarme o acorda a cada 30 s e a
// fila fica salva, então nada se perde se ele reiniciar.
chrome.alarms.create('octopus', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(a => { if (a.name === 'octopus') verificarPonte(); });
const restaurado = chrome.storage.session.get('estadoFila').then(r => {
  const salvo = r.estadoFila;
  if (!salvo?.prompts?.length || estado.prompts.length) return;
  estado = salvo;
  for (const p of estado.prompts) if (p.status === 'enviando') p.status = 'erro';
  if (estado.running) { estado.running = false; estado.paused = true; estado.message = 'O Chrome reiniciou a extensão no meio da fila. Clique em Continuar.'; }
}).catch(() => {});
let salvarTimer = null;

// ---------- Ponte octopus.ia (Claude Code) ----------
const PONTE = 'http://127.0.0.1:8765';
let ponteOnline = false, verificando = false;
async function postPonte(caminho, corpo) {
  try { await fetch(PONTE + caminho, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) }); return true; }
  catch (_) { return false; }
}
function reportarPonte() {
  if (!estado.tarefa) return;
  postPonte('/status', { tarefa: estado.tarefa, running: estado.running, paused: estado.paused, mensagem: estado.message,
    prompts: estado.prompts.map(p => ({ nome: p.name, status: p.status, download: p.download })) });
}
function entregarPonte(prompt) {
  if (!estado.tarefa || !prompt.caminhoBaixado || prompt.entregue) return;
  prompt.entregue = true;
  postPonte('/baixado', { tarefa: estado.tarefa, nome: prompt.name, caminho: prompt.caminhoBaixado });
}
async function verificarPonte() {
  if (verificando) return; verificando = true;
  try {
    await restaurado;
    const ligada = ((await chrome.storage.local.get('flowSettings')).flowSettings || {}).ponte !== false;
    if (!ligada) { if (ponteOnline) { ponteOnline = false; avisar(); } return; }
    const livre = !estado.running && !estado.paused ? 1 : 0;
    const r = await fetch(`${PONTE}/tarefa?livre=${livre}`, { cache: 'no-store' });
    const antes = ponteOnline; ponteOnline = r.ok;
    if (antes !== ponteOnline) avisar();
    if (!r.ok) return;
    const t = await r.json();
    if (t?.cancelar && t.cancelar === estado.tarefa) pararFila('Cancelado pelo Claude.');
    if (t?.id && Array.isArray(t.prompts)) {
      const cfg = (await chrome.storage.local.get('flowSettings')).flowSettings || {};
      const settings = { folder: (t.pasta || 'octopus-temp'), batch: cfg.batch || 20, interval: cfg.interval || 180, delay: cfg.delay || 3, baixar: true };
      const r2 = await iniciarFila(t.prompts.map(p => ({ name: p.nome, text: p.texto })), settings, t.id);
      if (!r2.ok) postPonte('/status', { tarefa: t.id, erro: r2.error, running: false, paused: false, mensagem: r2.error, prompts: [] });
    }
  } catch (_) { if (ponteOnline) { ponteOnline = false; avisar(); } }
  finally { verificando = false; }
}
setInterval(verificarPonte, 3000);
function pararFila(mensagem) {
  estado.running = false; estado.paused = false; estado.token++; estado.message = mensagem;
  soltarDebugger(); avisar();
}

// ---------- Imagens vistas na rede (funciona mesmo com a aba em segundo plano) ----------
const capturas = [];
function registrarCapturas(lista, tabId) {
  if (tabId == null || tabId !== estado.tabId) return;
  for (const i of lista || []) {
    if (!i?.url || i.lote) continue;
    capturas.push({ id: i.id || 'url:' + resolucao(i.url), url: i.url, t: Date.now() });
  }
  // Modo rápido: cada resposta do Flow traz o prompt que a gerou; baixa na hora com o nome certo.
  if (estado.settings?.baixar !== false && !estado.settings?.sequencial) imagens((lista || []).filter(i => !i.lote));
  if (capturas.length > 60) capturas.splice(0, capturas.length - 60);
}
async function abrirProjeto(tabId) {
  if (projetosEmAbertura.has(tabId)) return;
  projetosEmAbertura.add(tabId);
  try {
    // Aguarda o carregamento da página e procura o botão em português ou inglês.
    for (let tentativa = 0; tentativa < 30; tentativa++) {
      const aba = await chrome.tabs.get(tabId);
      const url = new URL(aba.url || 'about:blank');
      if (!['labs.google', 'flow.google', 'flow.google.com'].includes(url.hostname)) {
        if (url.href !== 'about:blank' && !url.href.startsWith('chrome://newtab')) throw new Error('A guia deixou de estar no Flow.');
        await esperar(1000); continue;
      }
      if (/\/project\//i.test(url.pathname)) return;
      if (aba.status !== 'complete') { await esperar(1000); continue; }
      try {
        const [resultado] = await chrome.scripting.executeScript({ target: { tabId }, func: () => {
          if (/\/project\//i.test(location.pathname) || document.querySelector('[role="textbox"][contenteditable="true"]')) return 'projeto';
          for (const el of document.querySelectorAll('button, a, [role="button"]')) {
            const texto = (el.textContent || '').trim().toLowerCase().replace(/\s+/g, ' ');
            const rotulo = (el.getAttribute('aria-label') || '').trim().toLowerCase();
            if (/(novo projeto|new project|criar projeto|create project)/.test(texto + ' ' + rotulo) && el.getClientRects().length) {
              el.click(); return 'clicado';
            }
          }
          return 'aguardando';
        }});
        if (resultado?.result === 'projeto' || resultado?.result === 'clicado') return;
      } catch (_) { /* A navegação ainda pode estar em andamento. */ }
      await esperar(1000);
    }
    throw new Error('Não encontrei o botão Novo projeto. Abra um projeto manualmente.');
  } finally { projetosEmAbertura.delete(tabId); }
}
function avisar() {
  chrome.runtime.sendMessage({ action: 'atualizacao' }).catch(() => {});
  if (salvarTimer) return;
  salvarTimer = setTimeout(() => { salvarTimer = null; chrome.storage.session.set({ estadoFila: estado }).catch(() => {}); reportarPonte(); }, 500);
}
// Só sugere nomes para downloads iniciados por esta extensão.
chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  if (item.byExtensionId !== chrome.runtime.id) return;
  const chave = `flow-download:${item.url}`;
  const local = nomesDeDownload.get(item.url);
  if (local) {
    nomesDeDownload.delete(item.url);
    chrome.storage.session.remove(chave).catch(() => {});
    suggest({ filename: local, conflictAction: 'uniquify' });
    return;
  }
  chrome.storage.session.get(chave).then(dados => {
    const nome = dados[chave];
    if (nome) {
      chrome.storage.session.remove(chave).catch(() => {});
      suggest({ filename: nome, conflictAction: 'uniquify' });
    } else suggest();
  }).catch(() => suggest());
  return true;
});
async function registrarNomeDownload(url, nome) {
  nomesDeDownload.set(url, nome);
  try { await chrome.storage.session.set({ [`flow-download:${url}`]: nome }); } catch (_) {}
}
function conferirDestino(prompt, item) {
  if (!item?.filename) return;
  prompt.caminhoBaixado = item.filename;
  const pasta = String(estado.settings.folder || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '').toLowerCase();
  const caminho = item.filename.replace(/\\/g, '/').toLowerCase();
  const diretorio = caminho.slice(0, caminho.lastIndexOf('/'));
  prompt.pastaDiferente = !!pasta && !(diretorio === pasta || diretorio.endsWith('/' + pasta));
  if (prompt.pastaDiferente) estado.message = `O Chrome salvou ${prompt.name || 'uma imagem'} fora da pasta escolhida. Veja o caminho na fila.`;
}
function letra(n) { let s = ''; do { s = String.fromCharCode(97 + n % 26) + s; n = Math.floor(n / 26) - 1; } while (n >= 0); return s; }
function resolucao(url) { return url.replace(/=(s\d+|w\d+-h\d+)(-[a-z0-9]+)*$/i, '=s0'); }
function imagens(lista) {
  if (!estado.prompts.length) return;
  for (const imagem of lista || []) {
    if (!imagem.url) continue;
    const url = resolucao(imagem.url), chave = imagem.id ? 'id:' + imagem.id : 'url:' + url;
    if (vistos.has(chave) || vistos.has('url:' + url)) continue;
    const texto = normalizar(imagem.prompt);
    const encontrados = texto ? estado.prompts.filter(p => normalizar(p.text) === texto) : [];
    const prompt = encontrados.length === 1 ? encontrados[0] : null;
    // Respostas em lote também podem conter itens antigos do projeto.
    if (imagem.lote && (!prompt || prompt.status === 'pendente')) continue;
    vistos.add(chave); vistos.add('url:' + url);
    let nome;
    if (prompt) {
      const variacao = prompt.variacoes++;
      prompt.gerado = true;
      if (prompt.status !== 'enviando') prompt.status = 'gerado';
      const base = prompt.name || `cena_${String(prompt.index + 1).padStart(3, '0')}`;
      nome = variacao === 0 ? base : `${base}_${letra(variacao)}`;
    } else nome = `sem_correspondencia/imagem_${crypto.randomUUID()}`;
    const ext = /\.png(?:\?|$)/i.test(url) ? 'png' : /\.webp(?:\?|$)/i.test(url) ? 'webp' : 'jpg';
    if (prompt) prompt.download = 'iniciando';
    chrome.downloads.download({ url, filename: `${estado.settings.folder}/${nome}.${ext}`, conflictAction: 'uniquify', saveAs: false }).then(id => {
      if (prompt) { prompt.download = 'em andamento'; downloadsEmAndamento.set(id, prompt); }
      avisar();
    }).catch(e => { if (prompt) prompt.download = 'falhou'; estado.message = 'Falha no download: ' + e.message; avisar(); });
  }
  avisar();
}
chrome.downloads.onChanged.addListener(delta => {
  const prompt = downloadsEmAndamento.get(delta.id);
  if (!prompt || !delta.state) return;
  if (delta.state.current === 'complete') {
    prompt.download = 'concluído'; downloadsEmAndamento.delete(delta.id);
    chrome.downloads.search({ id: delta.id }).then(items => { conferirDestino(prompt, items[0]); entregarPonte(prompt); avisar(); }).catch(() => {});
  }
  else if (delta.state.current === 'interrupted') { prompt.download = 'falhou'; downloadsEmAndamento.delete(delta.id); estado.message = 'Um download foi interrompido. Confira o histórico de downloads do Chrome.'; }
  avisar();
});
async function clicar(tabId, ponto) {
  const alvo = { tabId };
  await garantirDebugger(tabId);
  const [medida] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', func: () => {
    const host = document.querySelector('flow-generate-icon-button');
    const el = host?.querySelector('button:not([disabled])') || host;
    if (!el || !el.getClientRects().length || el.getAttribute('aria-disabled') === 'true') return null;
    const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }});
  if (medida?.result) ponto = medida.result;
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await chrome.debugger.sendCommand(alvo, 'Input.dispatchMouseEvent', { type, x: Math.round(ponto.x), y: Math.round(ponto.y), button: type === 'mouseMoved' ? 'none' : 'left', clickCount: 1 });
  return true;
}
async function enviarPrompt(tabId, texto) {
  const [preenchido] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', args: [texto], func: texto => {
    const campo = document.querySelector('[role="textbox"][contenteditable="true"]') || document.querySelector('[role="textbox"]');
    if (!campo) return false;
    const chave = Object.keys(campo).find(k => k.startsWith('__reactFiber$'));
    let fibra = campo[chave], editor;
    for (let i = 0; i < 50 && fibra; i++, fibra = fibra.return) {
      const candidato = fibra.memoizedProps?.editor || fibra.memoizedProps?.value;
      if (candidato?.insertText) { editor = candidato; break; }
    }
    if (!editor) return false;
    editor.withoutNormalizing(() => { try { editor.select({ anchor: editor.start([]), focus: editor.end([]) }); editor.deleteFragment(); } catch (_) {} editor.insertText(texto); });
    campo.focus(); campo.dispatchEvent(new Event('input', { bubbles: true, composed: true })); campo.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
    return true;
  }});
  if (!preenchido?.result) {
    // O Flow atual usa ProseMirror. A inserção pelo debugger gera entrada real
    // para o editor, sem modificar seu DOM por fora do modelo interno.
    const alvo = { tabId };
    {
      await garantirDebugger(tabId);
      const [campo] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', func: () => {
        const el = document.querySelector('.ProseMirror[contenteditable="true"][role="textbox"]');
        if (!el) return null;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return null;
        return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
      }});
      if (!campo?.result) throw new Error('Campo de edição do Flow não encontrado.');
      const { x, y } = campo.result;
      await chrome.debugger.sendCommand(alvo, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
      await chrome.debugger.sendCommand(alvo, 'Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
      await chrome.debugger.sendCommand(alvo, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
      await chrome.debugger.sendCommand(alvo, 'Input.dispatchKeyEvent', { type: 'keyDown', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65, modifiers: 2 });
      await chrome.debugger.sendCommand(alvo, 'Input.dispatchKeyEvent', { type: 'keyUp', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65, modifiers: 2 });
      await chrome.debugger.sendCommand(alvo, 'Input.insertText', { text: texto });
    }
  }
  await esperar(800);
  const [resultado] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', func: () => {
    const botoes = [...document.querySelectorAll('button')].filter(b => b.offsetParent !== null && !b.disabled);
    const icones = ['arrow_forward','arrow_upward','send','north','east','chevron_right','navigation','publish'];
    const campo = document.querySelector('[role="textbox"]'), cr = campo?.getBoundingClientRect();
    const gerar = document.querySelector('flow-generate-icon-button');
    let botao = gerar?.querySelector('button:not([disabled])') || (gerar?.getAttribute('aria-disabled') !== 'true' && gerar?.getClientRects().length ? gerar : null) || botoes.find(b => icones.includes(b.querySelector('i')?.textContent?.trim())) || botoes.find(b => b.type === 'submit') || botoes.find(b => /send|submit|enviar|generate|gerar|create|criar/i.test((b.getAttribute('aria-label') || '') + ' ' + (b.title || '')));
    if (!botao && cr) botao = botoes.find(b => { const r = b.getBoundingClientRect(); return b.querySelector('svg') && r.left >= cr.left && Math.abs(r.top + r.height / 2 - (cr.top + cr.height / 2)) < cr.height + 80; });
    if (!botao) return null;
    const r = botao.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }});
  if (!resultado?.result) throw new Error('Botão de gerar não encontrado.');
  await clicar(tabId, resultado.result);
  await esperar(1000);
  const [conferir] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', args: [texto], func: texto => {
    const campo = document.querySelector('[role="textbox"]');
    return !campo || !(campo.textContent || '').trim().toLowerCase().includes(texto.trim().slice(0, 20).toLowerCase());
  }});
  if (!conferir?.result) throw new Error('O Flow não confirmou o envio do prompt.');
}
async function contagem(segundos, token) {
  for (let n = Math.max(0, segundos); n > 0 && estado.running && estado.token === token; n--) { estado.message = `Aguardando próximo lote: ${n}s`; avisar(); await esperar(1000); }
}
// Usa somente as imagens da grade do projeto, não ícones ou fotos do perfil.
async function lerGrade(tabId) {
  const [resultado] = await chrome.scripting.executeScript({ target: { tabId }, func: () => {
    const itens = [];
    for (const img of document.querySelectorAll('flow-grid-tile-container flow-image-tile img.image[data-media-id]')) {
      const id = img.getAttribute('data-media-id');
      const endereco = img.currentSrc || img.src;
      try {
        const url = new URL(endereco);
        // O Flow já serviu as imagens por flow-content.google/image/ e hoje usa flow.google.com/asb/.
        const flow = (url.hostname === 'flow-content.google' && url.pathname.startsWith('/image/')) ||
          (/^(flow\.google(\.com)?|labs\.google)$/.test(url.hostname) && url.pathname.startsWith('/asb/')) ||
          url.hostname.endsWith('.googleusercontent.com');
        if (id && url.protocol === 'https:' && flow) itens.push({ id, url: endereco });
      } catch (_) {}
    }
    return itens;
  }});
  if (!Array.isArray(resultado?.result)) throw new Error('Não foi possível ler a grade de imagens do Flow.');
  return resultado.result;
}

async function baixarSequencial(prompt, imagem) {
  const url = resolucao(imagem.url);
  const nome = prompt.name || `cena_${String(prompt.index + 1).padStart(3, '0')}`;
  const ext = /\.png(?:\?|$)/i.test(url) ? 'png' : /\.webp(?:\?|$)/i.test(url) ? 'webp' : 'jpg';
  prompt.download = 'iniciando'; prompt.gerado = true; prompt.status = 'gerado'; avisar();
  try {
    const filename = `${estado.settings.folder}/${nome}.${ext}`;
    await registrarNomeDownload(url, filename);
    const id = await chrome.downloads.download({ url, filename, conflictAction: 'uniquify', saveAs: false });
    prompt.download = 'em andamento'; prompt.downloadId = id; downloadsEmAndamento.set(id, prompt);
    // Um download pequeno pode terminar antes de o listener receber o ID.
    const [item] = await chrome.downloads.search({ id }).catch(() => []);
    conferirDestino(prompt, item);
    if (item?.state === 'complete') { prompt.download = 'concluído'; downloadsEmAndamento.delete(id); entregarPonte(prompt); }
    if (item?.state === 'interrupted') { prompt.download = 'falhou'; downloadsEmAndamento.delete(id); }
    avisar();
  } catch (e) { prompt.download = 'falhou'; throw new Error('Não foi possível baixar a imagem: ' + e.message); }
}

async function aguardarImagem(prompt, token) {
  const anteriores = new Set(prompt.imagensAntes || []);
  let candidato = null, repeticoes = 0;
  for (let tentativa = 0; tentativa < 120 && estado.running && estado.token === token; tentativa++) {
    const grade = await lerGrade(estado.tabId);
    const novos = [...new Map(grade.filter(i => !anteriores.has(i.id)).map(i => [i.id, i])).values()];
    if (novos.length > 1) throw new Error('Apareceu mais de uma imagem nova. Confira o Flow antes de continuar.');
    if (novos.length === 1) {
      if (candidato?.id === novos[0].id) repeticoes++; else { candidato = novos[0]; repeticoes = 1; }
      if (repeticoes >= 3) return novos[0];
    } else {
      // Sem novidade na grade (aba em segundo plano não desenha): usa o que veio pela rede.
      const rede = [...new Map(capturas.filter(c => c.t >= (prompt.enviadoEm || 0) && !anteriores.has(c.id)).map(c => [c.id, c])).values()];
      if (rede.length > 1) throw new Error('Apareceu mais de uma imagem nova. Confira o Flow antes de continuar.');
      if (rede.length === 1) {
        if (candidato?.id === rede[0].id) repeticoes++; else { candidato = rede[0]; repeticoes = 1; }
        if (repeticoes >= 2) return rede[0];
      } else { candidato = null; repeticoes = 0; }
    }
    await esperar(1000);
  }
  if (!estado.running || estado.token !== token) return null;
  throw new Error('A imagem ainda não apareceu. Confira o Flow e clique em Continuar para aguardar novamente.');
}

async function aguardarDownload(prompt, token) {
  for (let i = 0; i < 120 && estado.running && estado.token === token; i++) {
    if (prompt.downloadId != null && i % 2 === 0) {
      const [item] = await chrome.downloads.search({ id: prompt.downloadId }).catch(() => []);
      conferirDestino(prompt, item);
      if (item?.state === 'complete') { prompt.download = 'concluído'; downloadsEmAndamento.delete(prompt.downloadId); entregarPonte(prompt); avisar(); }
      // Arquivo sem nome depois de alguns segundos = o Chrome abriu a janela "Salvar como".
      if (item?.state === 'in_progress' && !item.filename && i >= 6) { estado.message = 'O Chrome está perguntando onde salvar. Desligue "Perguntar onde salvar cada arquivo" em chrome://settings/downloads.'; avisar(); }
      if (item?.state === 'interrupted') { prompt.download = 'falhou'; downloadsEmAndamento.delete(prompt.downloadId); avisar(); }
    }
    if (prompt.download === 'concluído') return true;
    if (prompt.download === 'falhou') throw new Error('O download falhou. Confira o histórico do Chrome.');
    await esperar(1000);
  }
  if (!estado.running || estado.token !== token) return false;
  throw new Error('O download ainda não terminou. Confira o histórico do Chrome.');
}
async function executar(token) {
  if (estado.settings?.baixar !== false && !estado.settings?.sequencial) return executarRapido(token);
  let enviados = 0;
  for (const p of estado.prompts) {
    if (!estado.running || estado.token !== token) return;
    if (!['pendente', 'enviado', 'gerado'].includes(p.status) || p.download === 'concluído' || p.download === 'manual') continue;
    if (p.status === 'pendente' && enviados && enviados % estado.settings.batch === 0) await contagem(Math.max(1, Math.round(estado.settings.interval * (0.85 + Math.random() * 0.3))), token);
    if (!estado.running || estado.token !== token) return;
    try {
      if (p.status === 'pendente') {
        p.imagensAntes = (await lerGrade(estado.tabId)).map(i => i.id);
        if (!estado.running || estado.token !== token) return;
        p.status = 'enviando'; estado.message = `Enviando ${p.name || 'cena ' + (p.index + 1)}...`; avisar();
        p.enviadoEm = Date.now();
        await enviarPrompt(estado.tabId, p.text);
        p.status = 'enviado'; enviados++; avisar();
        // Modo "só gerar": não espera a imagem nem baixa; o Dono baixa depois, direto no Flow.
        if (estado.settings.baixar === false) {
          p.download = 'manual'; avisar();
          if (estado.running) await esperar(estado.settings.delay * 1000 * (0.7 + Math.random() * 0.6));
          continue;
        }
      }
      if (!estado.running || estado.token !== token) return;
      if (p.status === 'enviado') {
        estado.message = `Aguardando a imagem de ${p.name || 'cena ' + (p.index + 1)}...`; avisar();
        const imagem = await aguardarImagem(p, token);
        if (!imagem) return;
        p.imagemCapturada = imagem;
        await baixarSequencial(p, imagem);
      }
      if (!estado.running || estado.token !== token) return;
      if (p.status === 'gerado' && p.download === 'falhou' && p.imagemCapturada) await baixarSequencial(p, p.imagemCapturada);
      estado.message = `Baixando ${p.name || 'cena ' + (p.index + 1)}...`; avisar();
      if (!await aguardarDownload(p, token)) return;
    } catch (e) {
      if (p.status === 'enviando') p.status = 'erro';
      estado.running = false; estado.paused = true; estado.message = 'Fila pausada: ' + e.message; soltarDebugger(); avisar(); return;
    }
    if (estado.running) await esperar(estado.settings.delay * 1000 * (0.7 + Math.random() * 0.6));
  }
  if (!estado.running || estado.token !== token) return;
  estado.running = false;
  soltarDebugger();
  const foraDaPasta = estado.prompts.filter(p => p.pastaDiferente).length;
  if (estado.settings.baixar === false) { estado.message = `Concluído: ${estado.prompts.filter(p => p.download === 'manual').length} prompt(s) enviados. Baixe as imagens direto no Flow.`; avisar(); return; }
  estado.message = foraDaPasta ? `Concluído: ${foraDaPasta} imagem(ns) foram salvas fora da pasta escolhida. Veja o caminho na fila.` : `Concluído: ${estado.prompts.filter(p => p.download === 'concluído').length} imagem(ns) baixadas.`;
  avisar();
}
// Envia o lote inteiro sem esperar imagem por imagem; os downloads acontecem sozinhos
// conforme o Flow devolve cada imagem (com o prompt dela). No fim, espera as últimas.
async function executarRapido(token) {
  let enviados = 0;
  const vivo = () => estado.running && estado.token === token;
  for (const p of estado.prompts) {
    if (!vivo()) return;
    if (p.status !== 'pendente') continue;
    if (enviados && enviados % estado.settings.batch === 0) await contagem(Math.max(1, Math.round(estado.settings.interval * (0.85 + Math.random() * 0.3))), token);
    if (!vivo()) return;
    try {
      p.status = 'enviando'; estado.message = `Enviando ${p.name || 'cena ' + (p.index + 1)}...`; avisar();
      p.enviadoEm = Date.now();
      await enviarPrompt(estado.tabId, p.text);
      if (p.status === 'enviando') p.status = 'enviado';
      enviados++; avisar();
    } catch (e) {
      p.status = 'erro';
      estado.running = false; estado.paused = true; estado.message = 'Fila pausada: ' + e.message; soltarDebugger(); avisar(); return;
    }
    if (vivo()) await esperar(estado.settings.delay * 1000 * (0.7 + Math.random() * 0.6));
  }
  // Espera as imagens que ainda estão gerando/baixando (até 4 min sem chegar nada novo).
  let ultimo = -1, parado = 0;
  while (vivo()) {
    const faltam = estado.prompts.filter(p => ['enviado', 'gerado'].includes(p.status) && p.download !== 'concluído');
    if (!faltam.length) break;
    const prontos = estado.prompts.filter(p => p.download === 'concluído').length;
    if (prontos !== ultimo) { ultimo = prontos; parado = 0; } else parado++;
    if (parado >= 240) break;
    estado.message = `Tudo enviado. Baixando as imagens: ${prontos} de ${estado.prompts.length}...`; avisar();
    await esperar(1000);
  }
  if (!vivo()) return;
  estado.running = false;
  soltarDebugger();
  const sem = estado.prompts.filter(p => ['enviado', 'gerado'].includes(p.status) && !['concluído', 'em andamento', 'iniciando'].includes(p.download));
  for (const p of sem) { p.status = 'erro'; p.download = 'falhou'; }
  const ok = estado.prompts.filter(p => p.download === 'concluído').length;
  estado.message = sem.length ? `Concluído: ${ok} imagem(ns) baixadas. ${sem.length} não chegaram: clique em Reenviar erros ou baixe direto no Flow.` : `Concluído: ${ok} imagem(ns) baixadas.`;
  avisar();
}
async function acharProjetoAberto() {
  const abas = await chrome.tabs.query({});
  const candidatas = abas.filter(t => /^https:\/\/(labs\.google|flow\.google|flow\.google\.com)\//i.test(t.url || '') && (/flow/i.test(t.url || '') || /^https:\/\/flow\.google(?:\.com)?\//i.test(t.url || '')));
  candidatas.sort((a, b) => Number(!!b.active) - Number(!!a.active));
  let aba = null;
  for (const candidata of candidatas) {
    try {
      const [resultado] = await chrome.scripting.executeScript({ target: { tabId: candidata.id }, func: () => {
        const campo = document.querySelector('[role="textbox"][contenteditable="true"]');
        return !!campo && !!campo.getClientRects().length;
      }});
      if (resultado?.result) { aba = candidata; break; }
    } catch (_) {}
  }
  return aba;
}
async function abrirFlowSozinho() {
  // Usa uma guia do Flow que já esteja aberta (ex.: tela inicial) ou abre uma nova em segundo plano.
  let tabId = [...abasFlow.keys()][0];
  if (tabId == null) tabId = (await chrome.tabs.create({ url: 'https://flow.google.com/', active: false })).id;
  chrome.tabs.update(tabId, { autoDiscardable: false }).catch(() => {});
  try { await abrirProjeto(tabId); }
  catch (e) {
    const atual = await chrome.tabs.get(tabId).catch(() => null);
    if (/accounts\.google\.com/i.test(atual?.url || '')) throw new Error('O Flow pediu login. Entre na sua conta Google no Flow e peça de novo.');
    throw new Error('Não consegui criar o projeto no Flow: ' + e.message);
  }
  // Espera o campo de prompt do projeto novo aparecer.
  for (let i = 0; i < 45; i++) {
    await esperar(1000);
    try {
      const [r] = await chrome.scripting.executeScript({ target: { tabId }, func: () => {
        const campo = document.querySelector('[role="textbox"][contenteditable="true"]');
        return /\/project\//i.test(location.pathname) && !!campo && !!campo.getClientRects().length;
      }});
      if (r?.result) { await esperar(1500); return await chrome.tabs.get(tabId); }
    } catch (_) {}
  }
  throw new Error('O projeto novo do Flow não terminou de carregar. Confira a guia do Flow.');
}
async function iniciarFila(prompts, settings, tarefa = null) {
  await restaurado;
  if (estado.running) return { ok: false, error: 'Já existe um envio em andamento.' };
  if (estado.paused) return { ok: false, error: 'A fila está pausada. Use Continuar ou Parar antes de iniciar outra.' };
  let aba = await acharProjetoAberto();
  if (!aba && tarefa) {
    // Pedido do Claude sem Flow aberto: a extensão abre o Flow e cria um projeto sozinha.
    estado.message = 'Abrindo o Flow e criando um projeto...'; avisar();
    try { aba = await abrirFlowSozinho(); }
    catch (e) { return { ok: false, error: e.message }; }
  }
  if (!aba) return { ok: false, error: 'Abra um projeto no Google Flow antes de iniciar.' };
  estado = { running: true, paused: false, prompts: prompts.map((p, index) => ({ text: p.text, name: p.name, index, status: 'pendente', variacoes: 0, gerado: false })), settings, tabId: aba.id, token: estado.token + 1, message: tarefa ? 'Tarefa recebida do Claude. Preparando envio...' : 'Preparando envio...', tarefa };
  vistos.clear(); capturas.length = 0;
  // Impede o Chrome de descartar a aba do Flow para economizar memória.
  chrome.tabs.update(aba.id, { autoDiscardable: false }).catch(() => {});
  try {
    await chrome.scripting.executeScript({ target: { tabId: aba.id }, files: ['interceptor.js'], world: 'MAIN' });
    await chrome.scripting.executeScript({ target: { tabId: aba.id }, files: ['content.js'] });
    await chrome.tabs.sendMessage(aba.id, { action: 'configurar_prompts', prompts: estado.prompts.map(p => p.text) });
    await garantirDebugger(aba.id);
  } catch (e) { estado.running = false; soltarDebugger(); return { ok: false, error: 'Não foi possível conectar ao Flow: ' + e.message }; }
  avisar(); executar(estado.token);
  return { ok: true };
}
chrome.runtime.onMessage.addListener((req, sender, responder) => {
  // A associação e o download são feitos pela grade, um prompt por vez.
  if (req.action === 'imagens') { registrarCapturas(req.images, sender.tab?.id); responder({ ok: true }); return; }
  if (req.action === 'estado') { restaurado.then(() => responder({ ...estado, ponteOnline })); return true; }
  (async () => {
    if (req.action === 'abrir_projeto') {
      try { await abrirProjeto(req.tabId); responder({ ok: true }); }
      catch (e) { responder({ ok: false, error: e.message }); }
      return;
    }
    if (req.action === 'diagnostico') {
      const abas = await chrome.tabs.query({});
      const aba = abas.find(a => a.id === estado.tabId) || abas.find(a => /^https:\/\/flow\.google\.com\/project\//i.test(a.url || ''));
      if (!aba) return responder({ error: 'Abra o projeto do Flow para consultar o diagnóstico.' });
      try {
        const diagnostico = await chrome.tabs.sendMessage(aba.id, { action: 'obter_diagnostico' });
        const [grade] = await chrome.scripting.executeScript({ target: { tabId: aba.id }, args: [req.prompts || []], func: prompts => {
          const norm = s => String(s || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/\s+/g, ' ').trim();
          const tiles = [...document.querySelectorAll('flow-grid-tile-container')];
          let imagens = 0, correspondencias = 0;
          for (const tile of tiles) {
            const imagem = tile.querySelector('flow-image-tile img.image[data-media-id]');
            if (!imagem) continue;
            let url; try { url = new URL(imagem.currentSrc || imagem.src); } catch (_) { continue; }
            if (url.protocol !== 'https:' || !((url.hostname === 'flow-content.google' && url.pathname.startsWith('/image/')) || (/^(flow\.google(\.com)?|labs\.google)$/.test(url.hostname) && url.pathname.startsWith('/asb/')) || url.hostname.endsWith('.googleusercontent.com'))) continue;
            imagens++;
            const textos = [tile.getAttribute('aria-label'), tile.textContent, imagem.getAttribute('alt')].map(norm);
            if (prompts.some(p => textos.includes(norm(p)) && norm(p))) correspondencias++;
          }
          return { imagens, correspondencias };
        }});
        responder({ ...diagnostico, grade: grade?.result || null });
      }
      catch (_) { responder({ error: 'O capturador não está conectado. Atualize a extensão e recarregue a guia do projeto.' }); }
      return;
    }
    if (req.action === 'iniciar') return responder(await iniciarFila(req.prompts, req.settings));
    if (req.action === 'pausar' || req.action === 'parar') { estado.running = false; estado.paused = req.action === 'pausar'; estado.token++; estado.message = estado.paused ? 'Pausado.' : 'Parado.'; soltarDebugger(); avisar(); return responder({ ok: true }); }
    if (req.action === 'continuar' || req.action === 'reenviar') {
      if (estado.running || !estado.prompts.length) return responder({ error: 'Não há fila disponível para continuar.' });
      if (req.action === 'reenviar') for (const p of estado.prompts) if (p.status === 'erro') { p.status = 'pendente'; if (p.download === 'falhou') delete p.download; p.variacoes = 0; }
      if (!estado.prompts.some(p => ['pendente', 'enviado', 'gerado'].includes(p.status) && p.download !== 'concluído' && p.download !== 'manual')) return responder({ error: 'Nenhum prompt pendente.' });
      estado.running = true; estado.paused = false; estado.token++; await garantirDebugger(estado.tabId).catch(() => {}); responder({ ok: true }); executar(estado.token); return;
    }
    responder({ ok: false });
  })().catch(e => responder({ ok: false, error: e.message }));
  return true;
});
