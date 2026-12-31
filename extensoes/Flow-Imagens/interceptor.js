// Observa as respostas do próprio Flow sem enviar prompts a serviços externos.
(() => {
  if (window.__flowImagensInterceptor) return;
  window.__flowImagensInterceptor = true;
  // Registra somente nomes técnicos conhecidos e formatos, sem valores ou URLs.
  const diagnostico = [];
  let promptsEsperados = [];
  const normalizarTexto = texto => String(texto || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/\s+/g, ' ').trim();
  document.addEventListener('flow-definir-prompts', event => {
    promptsEsperados = (event.detail || []).filter(t => typeof t === 'string' && t.trim()).map(texto => ({ texto, normalizado: normalizarTexto(texto) }));
  });
  const camposConhecidos = new Set(['result','data','json','media','medias','images','image','generatedImage','results','outputs','workflows','fifeUrl','imageUrl','mediaUrl','uri','url','downloadUri','prompt','textInput','structuredPrompt','parts','requestData','promptInputs','error']);
  const operacoes = /batchGenerateImages|generateImages|generateImage|image\.generate|image\.batchGenerate|uploadImage|upsampleImage|batchGet|batchExecute|listMedia|listWorkflows|workflow|graphql|trpc|image|media|generation|generate|project|download|batch|rpc|api/i;
  function registrar(url, status, texto, tipoConteudo) {
    try {
      const caminho = new URL(url, location.href).pathname;
      const operacao = caminho.split('/').reverse().map(parte => parte.match(operacoes)).find(Boolean)?.[0];
      if (!operacao) return;
      const campos = new Set();
      let visitados = 0;
      let quadros = 0, jsonEmbutido = 0, listas = 0, objetos = 0;
      const enderecosImagem = new Set();
      function explorar(obj, profundidade) {
        if (++visitados > 10000 || profundidade > 12 || !obj) return;
        // O batchexecute pode embutir JSON em strings dentro de arrays.
        if (typeof obj === 'string') {
          const valor = obj.trim();
          if (valor.length <= 2000000 && (valor.startsWith('{') || valor.startsWith('['))) {
            try { const interno = JSON.parse(valor); jsonEmbutido++; explorar(interno, profundidade + 1); } catch (_) {}
          }
          // Apenas a família do domínio é registrada; o endereço nunca sai do navegador.
          if (/^https:\/\//i.test(valor)) {
            try {
              const host = new URL(valor).hostname.toLowerCase();
              if (host === 'flow-content.google') enderecosImagem.add('flow-content');
              else if (host === 'googleusercontent.com' || host.endsWith('.googleusercontent.com')) enderecosImagem.add('googleusercontent');
              else if (host === 'ggpht.com' || host.endsWith('.ggpht.com')) enderecosImagem.add('ggpht');
            } catch (_) {}
          }
          return;
        }
        if (typeof obj !== 'object') return;
        if (Array.isArray(obj)) { listas++; for (const item of obj.slice(0, 50)) explorar(item, profundidade + 1); return; }
        objetos++;
        for (const [chave, valor] of Object.entries(obj)) {
          if (camposConhecidos.has(chave)) campos.add(chave);
          explorar(valor, profundidade + 1);
        }
      }
      let formato = 'corpo não lido';
      try { explorar(JSON.parse(texto), 0); formato = 'JSON'; } catch (_) {}
      if (texto && formato !== 'JSON') {
        const entrada = texto.trimStart();
        if (entrada.startsWith(")]}'")) {
          formato = 'resposta em lote com prefixo de proteção';
          // Lê quadros JSON, ignorando as linhas de comprimento e o prefixo.
          for (const linha of entrada.slice(4).split(/\r?\n/)) {
            const quadro = linha.trim();
            if (!quadro.startsWith('[') && !quadro.startsWith('{')) continue;
            try { const estrutura = JSON.parse(quadro); quadros++; explorar(estrutura, 0); } catch (_) {}
          }
        } else formato = 'texto não JSON';
      }
      // Content-Type descreve o formato, não contém a resposta nem dados de acesso.
      const tipo = String(tipoConteudo || '').split(';')[0].replace(/[^a-z0-9.+/-]/gi, '').slice(0, 80) || 'não informado';
      diagnostico.push({ operacao, status, formato, tipo, campos: [...campos].sort(), quadros, jsonEmbutido, listas, objetos, familiasImagem: [...enderecosImagem].sort() });
      if (diagnostico.length > 40) diagnostico.shift();
    } catch (_) {}
  }
  document.addEventListener('flow-diagnostico-pedir', () => {
    document.dispatchEvent(new CustomEvent('flow-diagnostico-retorno', { detail: { ativo: true, registros: diagnostico.slice() } }));
  });
  function promptDaRequisicao(corpo) {
    try {
      const data = JSON.parse(corpo);
      const encontrados = new Set();
      function visitar(obj, profundidade) {
        if (!obj || typeof obj !== 'object' || profundidade > 12) return;
        for (const [chave, valor] of Object.entries(obj)) {
          if ((chave === 'prompt' || chave === 'textInput') && typeof valor === 'string' && valor.trim()) encontrados.add(valor);
          else if (chave === 'structuredPrompt' && valor?.parts) {
            const texto = valor.parts.map(p => p.text || '').join('');
            if (texto.trim()) encontrados.add(texto);
          } else visitar(valor, profundidade + 1);
        }
      }
      visitar(data, 0);
      return encontrados.size === 1 ? [...encontrados][0] : '';
    } catch (_) { return ''; }
  }
  // Mantém os caminhos alternativos de URL usados na extensão original.
  function extrairUrlImagem(obj) {
    if (!obj) return '';
    return obj.fifeUrl || obj.uri || obj.url || obj.downloadUri || obj.imageUrl || obj.mediaUrl ||
      obj.image?.fifeUrl || obj.image?.uri || obj.image?.url || obj.image?.downloadUri ||
      obj.generatedImage?.fifeUrl || obj.generatedImage?.uri || obj.generatedImage?.url ||
      obj.media?.fifeUrl || obj.media?.uri || obj.media?.url || '';
  }
  function processar(texto, promptPedido) {
    try {
      let dados = JSON.parse(texto);
      if (Array.isArray(dados) && dados[0]?.result) dados = dados[0].result.data?.json || dados[0].result.data || dados[0].result;
      let lista = dados.media || dados.images || dados.results || [];
      if (!Array.isArray(lista)) lista = [];
      if (!lista.length && dados.name) lista = [dados];
      const imagens = lista.map(m => {
        const g = m.image?.generatedImage || {};
        const url = g.fifeUrl || g.uri || g.url || g.downloadUri || extrairUrlImagem(m);
        const prompt = g.prompt || g.requestData?.promptInputs?.[0]?.textInput || g.requestData?.promptInputs?.[0]?.structuredPrompt?.parts?.[0]?.text || m.prompt || m.text || promptPedido || '';
        return { url, prompt, id: m.name || g.mediaId || '' };
      }).filter(i => i.url);
      if (imagens.length) document.dispatchEvent(new CustomEvent('flow-imagens-geradas', { detail: imagens }));
    } catch (e) { console.warn('[Flow Imagens] Resposta de imagem não reconhecida:', e.message); }
  }
  // Procura imagens com prompt explícito dentro de quadros batchexecute.
  // Não usa a ordem de chegada para adivinhar a qual prompt pertence.
  function processarLote(texto) {
    const entrada = String(texto || '').trimStart();
    if (!entrada.startsWith(")]}'")) return;
    const imagens = [], urls = new Set();
    let visitados = 0;
    function examinar(obj, profundidade) {
      if (++visitados > 10000 || profundidade > 12 || !obj) return;
      if (typeof obj === 'string') {
        const valor = obj.trim();
        if (valor.length <= 2000000 && (valor.startsWith('{') || valor.startsWith('['))) {
          try { examinar(JSON.parse(valor), profundidade + 1); } catch (_) {}
        }
        return;
      }
      if (typeof obj !== 'object') return;
      if (Array.isArray(obj)) { for (const item of obj.slice(0, 100)) examinar(item, profundidade + 1); return; }
      const gen = obj.image?.generatedImage || obj.generatedImage;
      if (gen && typeof gen === 'object') {
        const url = extrairUrlImagem(gen);
        const prompt = gen.prompt || gen.requestData?.promptInputs?.[0]?.textInput || gen.requestData?.promptInputs?.[0]?.structuredPrompt?.parts?.[0]?.text || obj.prompt || obj.text || '';
        if (typeof url === 'string' && /^https:\/\//i.test(url) && typeof prompt === 'string' && prompt.trim() && !urls.has(url)) {
          urls.add(url); imagens.push({ url, prompt, id: obj.name || gen.mediaId || '', lote: true });
        }
      }
      for (const valor of Object.values(obj)) examinar(valor, profundidade + 1);
    }
    for (const linha of entrada.slice(4).split(/\r?\n/)) {
      const quadro = linha.trim();
      if (!quadro.startsWith('[') && !quadro.startsWith('{')) continue;
      try {
        const estrutura = JSON.parse(quadro);
        examinar(estrutura, 0);
      } catch (_) {}
    }
    if (imagens.length) document.dispatchEvent(new CustomEvent('flow-imagens-geradas', { detail: imagens }));
  }
  const corresponde = url => /batchGenerateImages|generateImages|image\.generate|image\.batchGenerate|generateImage/i.test(url);
  const fetchOriginal = window.fetch;
  window.fetch = function (...args) {
    const url = typeof args[0] === 'string' ? args[0] : args[0]?.url || '';
    const resposta = fetchOriginal.apply(this, args);
    const promptPedido = corresponde(url) ? promptDaRequisicao(args[1]?.body) : '';
    if (corresponde(url)) resposta.then(r => { if (r.ok) r.clone().text().then(t => processar(t, promptPedido)).catch(() => {}); }).catch(() => {});
    if (operacoes.test(url)) resposta.then(r => {
      const tipo = r.headers.get('content-type') || '';
      if (/json|text|javascript/i.test(tipo)) r.clone().text().then(t => {
        registrar(url, r.status, t, tipo);
        if (r.ok && /batchexecute/i.test(url)) processarLote(t);
      }).catch(() => {});
      else registrar(url, r.status, '', tipo);
    }).catch(() => {});
    return resposta;
  };
  const abrir = XMLHttpRequest.prototype.open, enviar = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) { this.__flowUrl = String(url); return abrir.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function () {
    const promptPedido = corresponde(this.__flowUrl || '') ? promptDaRequisicao(arguments[0]) : '';
    if (corresponde(this.__flowUrl || '')) this.addEventListener('load', function () { if (this.status >= 200 && this.status < 300) processar(this.responseText, promptPedido); });
    if (operacoes.test(this.__flowUrl || '')) this.addEventListener('load', function () { try { const texto = typeof this.responseText === 'string' ? this.responseText : ''; registrar(this.__flowUrl, this.status, texto, this.getResponseHeader('content-type')); if (this.status >= 200 && this.status < 300 && /batchexecute/i.test(this.__flowUrl)) processarLote(texto); } catch (_) {} });
    return enviar.apply(this, arguments);
  };
})();
