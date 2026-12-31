const $ = id => document.getElementById(id);
const enviar = msg => chrome.runtime.sendMessage(msg);
// Lê o formato do roteiro: título numerado com chave e bloco de texto.
function lerPrompts(raw) {
  const titulos = [...raw.matchAll(/^###\s+\d+\.\s+([^\s(]+)[^\n]*\r?$/gm)];
  if (!titulos.length) {
    if (/^###\s|^```/m.test(raw)) throw new Error('Formato inválido: use títulos como ### 1. nome seguidos de um bloco entre três crases.');
    return raw.split(/\n\s*\n/).map(s => s.trim()).filter(Boolean).map(text => ({ text, name: '' }));
  }
  const nomes = new Set();
  return titulos.map((titulo, i) => {
    const name = titulo[1];
    if (!/^[a-zA-Z0-9_-]+$/.test(name) || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(name)) throw new Error(`Nome inválido: ${name}. Use letras, números, hífen ou sublinhado.`);
    if (nomes.has(name.toLowerCase())) throw new Error(`Nome repetido: ${name}. Cada imagem precisa de uma chave única.`);
    nomes.add(name.toLowerCase());
    const bloco = raw.slice(titulo.index + titulo[0].length, titulos[i + 1]?.index ?? raw.length);
    const encontrado = bloco.match(/(?:^|\n)```[^\n]*\r?\n([\s\S]*?)\r?\n```(?:\s|$)/);
    const text = encontrado?.[1].trim();
    if (!text) throw new Error(`O prompt ${name} está vazio ou sem bloco entre três crases.`);
    return { name, text };
  });
}
async function atualizar() {
  const s = await enviar({ action: 'estado' });
  $('status').textContent = s.message || 'Abra um projeto do Flow para começar.';
  const ligada = $('ponteLigada').checked;
  $('ponte').textContent = !ligada ? 'Desligada: só uso manual. Pedidos do Claude ficam esperando até você ligar.' : s.ponteOnline ? 'Conectada ao octopus.ia. Quando o Claude manda, já vem tudo configurado.' : 'Ligada, mas o octopus.ia não respondeu (app fechado?).';
  $('ponte').className = 'ponte' + (s.ponteOnline ? ' on' : '');
  const prompts = s.prompts || [];
  const enviados = prompts.filter(p => ['enviado', 'gerado', 'sem confirmação'].includes(p.status)).length;
  const baixados = prompts.filter(p => p.download === 'concluído').length;
  const erros = prompts.filter(p => p.status === 'erro' || p.download === 'falhou').length;
  $('sentCount').textContent = enviados;
  $('downloadCount').textContent = baixados;
  $('errorCount').textContent = erros;
  $('queueCount').textContent = `${prompts.length} prompts`;
  $('progressFill').style.width = `${prompts.length ? Math.round(enviados / prompts.length * 100) : 0}%`;
  $('progressText').textContent = `${enviados} de ${prompts.length} enviados`;
  const rotulos = { pendente: 'Pendente', enviando: 'Enviando', enviado: 'Enviado · gerando', gerado: 'Imagem recebida', 'sem confirmação': 'Sem confirmação de download', erro: 'Erro ao enviar' };
  $('list').replaceChildren(...prompts.map(p => {
    const li = document.createElement('li');
    li.className = 'queue-item ' + (p.status === 'erro' || p.download === 'falhou' ? 'error' : p.download === 'concluído' ? 'done' : p.status === 'enviando' ? 'sending' : '');
    const numero = document.createElement('span'); numero.className = 'queue-number'; numero.textContent = String(p.index + 1).padStart(3, '0');
    const info = document.createElement('div'); info.className = 'queue-info';
    const nome = document.createElement('strong'); nome.textContent = p.name || 'Prompt ' + (p.index + 1); nome.title = p.text;
    const status = document.createElement('span'); status.className = 'queue-status';
    status.textContent = p.download === 'manual' ? 'Enviado · baixe direto no Flow' : p.download === 'concluído' ? (p.pastaDiferente ? `Salvo fora da pasta: ${p.caminhoBaixado}` : 'Download concluído') : p.download === 'falhou' ? 'Falha no download' : p.download === 'em andamento' ? 'Baixando' : rotulos[p.status] || p.status;
    // Barrinha de cada prompt: enviando 25%, aguardando imagem 50%, baixando 75%, pronto 100%.
    const falhou = p.status === 'erro' || p.download === 'falhou';
    const pct = p.download === 'concluído' || p.download === 'manual' ? 100 : p.download === 'em andamento' || p.download === 'iniciando' ? 75 : p.status === 'gerado' ? 70 : p.status === 'enviado' ? 50 : p.status === 'enviando' ? 25 : 0;
    const barra = document.createElement('div'); barra.className = 'mini' + (falhou ? ' falhou' : pct === 100 ? ' ok' : '');
    const cheio = document.createElement('span'); cheio.style.width = (falhou ? 100 : pct) + '%'; barra.append(cheio);
    info.append(nome, status, barra); li.append(numero, info); return li;
  }));
  // Fila em andamento ou pausada: trava a edição para a lista não mudar no meio.
  const travado = !!(s.running || s.paused);
  for (const id of ['prompts', 'folder', 'batch', 'interval', 'delay', 'baixar']) $(id).disabled = travado;
  $('queueCount').textContent = travado ? `${prompts.length} prompts · edição travada` : `${prompts.length} prompts`;
  $('start').disabled = !!s.running;
  $('pause').disabled = !s.running;
  $('resume').disabled = !s.paused || !prompts.some(p => ['pendente', 'enviado', 'gerado'].includes(p.status) && p.download !== 'concluído');
  $('stop').disabled = !s.running && !s.paused;
  $('retry').disabled = !!s.running || !prompts.some(p => p.status === 'erro');
}
$('start').onclick = async () => {
  let prompts;
  try { prompts = lerPrompts($('prompts').value); }
  catch (e) { $('status').textContent = e.message; return; }
  if (!prompts.length) { $('status').textContent = 'Cole pelo menos um prompt.'; return; }
  const folder = $('folder').value.trim() || 'Flow-Imagens';
  if (/[\\/:*?"<>|]/.test(folder) || /[. ]$/.test(folder) || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(folder)) {
    $('status').textContent = 'Nome de pasta inválido. Use um nome simples, sem barras nem caracteres especiais do Windows.'; return;
  }
  const settings = { folder, batch: +$('batch').value || 20, interval: +$('interval').value || 180, delay: +$('delay').value || 3, baixar: $('baixar').checked, ponte: $('ponteLigada').checked };
  await chrome.storage.local.set({ flowSettings: settings, flowInputRoteiro: $('prompts').value });
  const r = await enviar({ action: 'iniciar', prompts, settings });
  if (!r.ok) $('status').textContent = r.error;
  else await atualizar();
};
for (const [id, action] of [['pause','pausar'],['resume','continuar'],['stop','parar'],['retry','reenviar']]) $(id).onclick = async () => { const r = await enviar({ action }); if (r?.error) $('status').textContent = r.error; else await atualizar(); };
function mostrarPasta() { $('pastaBox').hidden = !$('baixar').checked; }
$('baixar').onchange = async () => {
  mostrarPasta();
  const atual = (await chrome.storage.local.get('flowSettings')).flowSettings || {};
  await chrome.storage.local.set({ flowSettings: { ...atual, baixar: $('baixar').checked } });
};
$('ponteLigada').onchange = async () => {
  const atual = (await chrome.storage.local.get('flowSettings')).flowSettings || {};
  await chrome.storage.local.set({ flowSettings: { ...atual, ponte: $('ponteLigada').checked } });
  atualizar();
};
$('diagnostico').onclick = async () => {
  let prompts = [];
  try { prompts = lerPrompts($('prompts').value).map(p => p.text); } catch (_) {}
  const r = await enviar({ action: 'diagnostico', prompts });
  $('diagnosticoResultado').hidden = false;
  if (r?.error) $('diagnosticoResultado').value = r.error;
  else if (!r?.ativo) $('diagnosticoResultado').value = 'O capturador não está ativo na página. Recarregue a guia do projeto depois de atualizar a extensão.';
  else if (!r.registros?.length) $('diagnosticoResultado').value = 'Capturador ativo, mas nenhuma operação de imagem foi observada desde o carregamento desta guia.';
  else $('diagnosticoResultado').value = r.registros.map(x => `${x.operacao} | HTTP ${x.status} | ${x.tipo || 'não informado'} | ${x.formato} | campos: ${x.campos.join(', ') || 'nenhum'} | quadros: ${x.quadros || 0} | JSON embutido: ${x.jsonEmbutido || 0} | listas: ${x.listas || 0} | objetos: ${x.objetos || 0} | fontes de imagem: ${(x.familiasImagem || []).join(', ') || 'nenhuma'}`).join('\n');
  if (r?.grade) $('diagnosticoResultado').value = `Na grade: ${r.grade.imagens} imagem(ns) com endereço do Flow; ${r.grade.correspondencias} com texto do prompt completo visível no mesmo item.\n\n` + $('diagnosticoResultado').value;
  else if (!r?.error) $('diagnosticoResultado').value = 'Na grade: verificação indisponível. Atualize a extensão e recarregue a guia do projeto.\n\n' + $('diagnosticoResultado').value;
};
chrome.runtime.onMessage.addListener(m => { if (m.action === 'atualizacao') atualizar(); });
chrome.storage.local.get(['flowSettings', 'flowInputRoteiro']).then(async r => {
  const s = r.flowSettings || {}; for (const key of ['folder','batch','interval','delay']) if (s[key] != null) $(key).value = s[key];
  $('baixar').checked = s.baixar !== false; mostrarPasta();
  $('ponteLigada').checked = s.ponte !== false;
  if (r.flowInputRoteiro != null) $('prompts').value = r.flowInputRoteiro;
  else {
    try { $('prompts').value = await (await fetch(chrome.runtime.getURL('prompts.txt'))).text(); }
    catch (_) { $('prompts').value = ''; }
  }
  atualizar();
});
