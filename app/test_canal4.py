"""Testes sem serviços externos. Não geram mídia, não iniciam a edição no PC."""
import io,json,sys,tempfile,unittest
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch,Mock
import numpy as np
import canal4 as c4
import canal4_corte as corte
import canal4_material as material
import canal4_travas as qa
import servidor as app

def lista(n=1):
    return [dict(id=j+1,fonte=(qa.OBRIGATORIAS+('envato_video',))[j%6],ativo=str(j),inicio=j*5,fim=(j+1)*5,frase='fala',origem='fonte')
            for j in range(12*n)]

class Travas(unittest.TestCase):
    def test_botao_normal_sem_iniciar(self):
        # O manipulador HTTP é o mesmo do botão. Somente a partida é substituída.
        req=Mock(path='/api/conversar')
        req._corpo.return_value=json.dumps({'nome':'simulacao','etapa':'edicao'}).encode()
        with patch.object(app,'pasta_video',return_value='isolado'),patch.object(app,'estado_video',return_value={'canal':'canal4'}),patch.object(c4,'iniciar') as start:
            app.App.do_POST(req)
            start.assert_called_once_with(app,'simulacao')
            req._json.assert_called_once_with({'ok':True})
    def test_botao_revisao(self):
        req=Mock(path='/api/canal4')
        with patch.object(app,'pasta_video',return_value='simulacao'),patch.object(app,'estado_video',return_value={'canal':'canal4'}),patch.object(app,'salvar_estado') as gravar,patch.object(c4,'iniciar') as start:
            req._corpo.return_value=json.dumps({'nome':'simulacao','acao':'revisao','ativo':False}).encode()
            app.App.do_POST(req)
            self.assertFalse(gravar.call_args.args[1]['claude_revisor'])
            start.assert_not_called()
            for acao in ('corrigir','aprovar'):
                req._corpo.return_value=json.dumps({'nome':'simulacao','acao':acao,'feedback':'luz'}).encode()
                app.App.do_POST(req)
                start.assert_called_with(app,'simulacao',acao,'luz')
    def test_sem_limite_claude(self):
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)/'_work'
            w.mkdir()
            c4.save(w/'preferencias-canal4.json',dict(piloto=True,versao=1,claude=True))
            e=c4.Edicao(td)
            with patch.object(c4.shutil,'which',return_value='claude'),patch.object(c4.sp,'run',return_value=Mock(returncode=1)) as chamada:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(e.conselho('direcao','teste'),[])
                    self.assertEqual(e.conselho('direcao','teste'),[])
                self.assertEqual(chamada.call_count,1)
    def test_proporcoes(self):
        sc=lista(3)
        for x in [s for s in sc if s['fonte'].endswith('foto') or s['fonte']=='ia_chatgpt'][:12]:
            x['fonte']='foto_historica'
        self.assertEqual([],qa.fontes(sc))
        sc[0]['fonte']='foto_historica'
        erro=str(qa.fontes(sc))
        self.assertIn('1/3',erro)
        self.assertIn('50%',erro)
    def test_critico_veta_slide(self):
        e=Mock()
        e.ask.return_value=dict(beleza=10,clareza=10,relacao=10,originalidade=10,proibicoes=['slide'])
        self.assertLess(c4.Edicao.criticar(e,'k','frase',None)['clareza'],8)
    def test_licencas_em_lote(self):
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)
            e=Mock(c=w,p=w,w=w)
            lote=[dict(ativo=str(i),fonte='storyblocks_video') for i in range(10)]
            def resposta(e,key):
                return {str(i):'simulado' for i in range(10)}
            with patch.object(material.footage,'na_biblioteca',return_value=None),patch.object(material,'ler_links',side_effect=resposta):
                self.assertEqual(len(material.links(e,lote)),10)
                e.gpt.assert_called_once()
                (w/'licencas-antes.jsonl').touch()
                self.assertEqual(len(material.links(e,lote)),10)
                e.gpt.assert_called_once()
    def test_blocos(self):
        for n in (8,10,12,16,22,24,25,32,75):
            lotes=list(material.blocos(list(range(n))))
            self.assertEqual(sum(lotes,[]),list(range(n)))
            self.assertTrue(all(8<=len(l)<=12 for l in lotes))
    def test_astra(self):
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)
            e=Mock(w=w,dir=w,c=w,ctx=[0,0,'v'],sc=lista()[:2],words=[],plan={'conceito':'x','fortes':[]},guia='teste')
            nome='m'+w.name.replace('-','')+'_1_0'
            html=nome+' __timelines assets/v0.mp4 assets/v1.mp4'
            e.ask.side_effect=[dict(html=html),dict(html=html+' revisto')]
            def fake(w,v,d):return dict(arquivos=['simulado'])
            with patch.object(corte,'folha',return_value='fake') as folha,patch.object(corte,'plano_limpo',return_value=Path(__file__)),patch.object(corte,'executar'),patch.object(c4.hf,'graphic',side_effect=fake) as gr:
                corte.momento(e,1,dict(primeira=1,ultima=2),0,'')
                self.assertTrue(all(x.kwargs['alto'] for x in e.ask.call_args_list))
                self.assertEqual(2,e.ask.call_count)
                self.assertEqual(['conferir','quadro','quadro','quadro','conferir','render'],[x.args[2]['op'] for x in gr.call_args_list])
                self.assertIn(5+0.0167,[t for _,t in folha.call_args.args[0]])
                e.aviso.assert_not_called()
    def _cena(self,ask,graphic,fluidez=None):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        w=Path(td.name)
        e=Mock(w=w,dir=w,c=w,ctx=[0,0,'v'],sc=lista()[:2],words=[],plan={'conceito':'x','fortes':[]},guia='teste')
        nome='m'+w.name.replace('-','')+'_1_0'
        html=nome+' __timelines assets/v0.mp4 assets/v1.mp4'
        e.ask.side_effect=lambda k,*a,**kw:ask(k,html)
        ops=[]
        def gr(w,v,d):
            ops.append(d['op'])
            graphic(d['op'],ops,(e.w/'hf'/nome/'index.html').read_text(encoding='utf8'))
            return dict(arquivos=['simulado'])
        with patch.object(corte,'folha',return_value='fake'),patch.object(corte,'plano_limpo',return_value=Path(__file__)),patch.object(corte,'executar',side_effect=fluidez),patch.object(c4.hf,'graphic',side_effect=gr):
            try:corte.momento(e,1,dict(primeira=1,ultima=2),0,'')
            except RuntimeError as ex:e.erro=str(ex)
        e.avisos_txt=str(e.aviso.call_args_list)
        e.html_final=(w/'hf'/nome/'index.html').read_text(encoding='utf8') if (w/'hf'/nome/'index.html').exists() else ''
        return e,ops
    def test_conserta_sem_plano_b(self):
        def gr(op,ops,html):
            if op=='conferir' and ops.count('conferir')<=2:raise RuntimeError('texto cortado em #valor')
        e,ops=self._cena(lambda k,h:dict(html=h),gr)
        self.assertEqual(4,e.ask.call_count)
        self.assertIn('texto cortado em #valor',e.ask.call_args_list[1].args[1])
        self.assertIn('conserto 2 de 2',e.avisos_txt)
        self.assertNotIn('plano B',e.avisos_txt)
        self.assertEqual('render',ops[-1])
    def test_conserta_travada(self):
        falhas=[RuntimeError('12 quadros travados'),None]
        e,ops=self._cena(lambda k,h:dict(html=h),lambda *a:None,fluidez=lambda *a:(_ for _ in ()).throw(x) if (x:=falhas.pop(0)) else '')
        self.assertEqual(2,ops.count('render'))
        self.assertIn('quadros travados',e.ask.call_args.args[1])
        self.assertNotIn('plano B',e.avisos_txt)
    def test_revisao_ruim_usa_primeira(self):
        def gr(op,ops,html):
            if 'pior' in html:raise RuntimeError('quebrou')
        e,ops=self._cena(lambda k,h:dict(html=h+(' pior' if 'revisao' in k else ' boa')),gr)
        self.assertIn('usando a primeira',e.avisos_txt)
        self.assertNotIn('plano B',e.avisos_txt)
        self.assertTrue(e.html_final.endswith(' boa'))
    def test_plano_b_so_no_fim(self):
        planos=[dict(foco=[10,20],de=1,para=1.1,origem=[1,2])]*2
        chamadas=[]
        def ask(k,h):
            chamadas.append(k)
            return dict(planos=planos) if len(chamadas)==4 else dict(html=h)
        def gr(op,ops,html):
            if op=='conferir':raise RuntimeError('quebrou')
        e,ops=self._cena(ask,gr)
        self.assertEqual(4,len(chamadas))
        self.assertIn('plano B',e.avisos_txt)
        self.assertEqual('render',ops[-1])
    def test_busca_refaz_so_a_ruim(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)
            u=lambda i,n:f'{i}{n}000000-0000-4000-8000-000000000000'
            lote=[dict(id=i,fonte='envato_video',visual='v',inicio=0,fim=5) for i in (1,2,3)]
            e=Mock(c=w,dir=w,w=w,sc=lote,excluidos=set())
            pedidos=[]
            def ask(k,texto,*a,**kw):
                pedidos.append((k,texto))
                n=int(k[-1]) if '-r' in k else 0
                ids=[1,2,3] if not n else [2]
                if k.startswith('escolha'):
                    self.assertTrue(all(f.is_file() for f in a[0]))
                    return dict(cenas=[dict(id=i,letra='' if i==2 and not n else 'B' if i==3 else 'A',motivo='época errada') for i in ids])
                # Observação no campo erro não pode derrubar a busca.
                return dict(erro='sem prévia visual',cenas=[dict(id=i,envato=[u(i,n)],storyblocks=[str(i*10+n),str(i*10+5)]) for i in ids])
            e.ask.side_effect=ask
            def eventos(e,k):
                todos=[(i,n) for i in (1,2,3) for n in range(3)]
                yield 'search',{},dict(items=[dict(item_uuid=u(*x),item_type='stock-video',thumbnail_url='x',duration=9,url='link') for x in todos])
                yield 'search_videos',{},dict(results=[dict(id=i*10+n,thumbnail_url='x',duration=9) for i,n in todos]+[dict(id=i*10+5,thumbnail_url='x',duration=1) for i in (1,2,3)])
            def baixar(url,dest,limite):Image.new('RGB',(40,24)).save(dest,'JPEG')
            with patch.object(material,'eventos',side_effect=eventos),patch.object(material,'baixar',side_effect=baixar):material.pesquisa(e,lote)
            self.assertEqual(['pesquisa-1-2-3','escolhapesquisa-1-2-3','pesquisa-2-r1','escolhapesquisa-2-r1'],[k for k,_ in pedidos])
            self.assertIn('época errada',pedidos[2][1])
            self.assertNotIn("'C'",pedidos[1][1])
            self.assertEqual([u(1,0),u(2,1),'30'],[s['ativo'] for s in lote])
            self.assertEqual(['envato_video','envato_video','storyblocks_video'],[s['fonte'] for s in lote])
    def test_foto_historica_vira_arquivo_do_banco(self):
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)
            s=dict(id=20,fonte='foto_historica',visual='enfermaria',busca='old ward',frase='f',inicio=0,fim=3)
            e=Mock(c=w,dir=w,w=w,sc=[s],excluidos=set())
            def pesquisa(e,lote):
                for x in lote:x['ativo']='123'
            def licenciar(e,x,urls):
                (w/'a.mp4').write_bytes(b'x');x['arquivo']='a.mp4'
            with patch.object(material,'trechos'),patch.object(material,'acervo',return_value=iter([])),patch.object(material,'pesquisa',side_effect=pesquisa),patch.object(material,'links',return_value={}),patch.object(material,'licenciar',side_effect=licenciar):material.preparar(e)
            self.assertEqual('storyblocks_video',s['fonte'])
            self.assertEqual('a.mp4',material.read(w/'material-20.json')['arquivo'])
            e.aviso.assert_called_once()
    def test_sem_material_vira_reconstituicao(self):
        def cena(i,f):return dict(id=i,fonte=f,visual='v',frase='f')
        falha=lambda e,p,m,n:{s['id']:'nada' for s in p}
        with patch.object(material,'pesquisar',side_effect=falha):
            sc=[cena(1,'envato_video'),cena(2,'storyblocks_video'),cena(3,'storyblocks_video')]
            material.pesquisa(Mock(sc=sc),[sc[2]])
            self.assertEqual('ia_chatgpt',sc[2]['fonte'])
            sc=[cena(1,'ia_chatgpt'),cena(2,'storyblocks_video'),cena(3,'storyblocks_video')]
            with self.assertRaises(RuntimeError):material.pesquisa(Mock(sc=sc),[sc[2]])
    def test_imagem_com_virgula_chega(self):
        import canal4
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)/'a, b'
            w.mkdir()
            (w/'foto.JPG').write_bytes(b'dados')
            visto=[]
            def popen(cmd,**k):
                f=cmd[cmd.index('-i')+1]
                visto.append((f,Path(f).read_bytes()))
                (w/'k.txt').write_text('ok')
                return Mock(returncode=0)
            e=Mock(c=w,env={})
            with patch.object(canal4.sp,'Popen',side_effect=popen):canal4.Edicao.gpt(e,'k','p',[w/'foto.JPG'])
            self.assertNotIn(',',visto[0][0])
            self.assertEqual(b'dados',visto[0][1])
            self.assertFalse(Path(visto[0][0]).exists())
    def test_trecho_mostra_a_acao(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc=d=6:s=320x180:r=10',str(w/'a.mp4')],check=True)
            s=dict(id=2,fonte='envato_video',ativo='x',arquivo='a.mp4',frase='cai',inicio=0,fim=2)
            e=Mock(c=w,dir=w,w=w)
            e.ask.return_value=dict(cenas=[dict(id=2,inicio=3.0)])
            material.trechos(e,[s])
            self.assertEqual(3.0,s['offset'])
            material.trechos(e,[s])
            self.assertEqual(1,e.ask.call_count)
    def test_acervo_espera_e_simplifica(self):
        ok=lambda ps:Mock(status_code=200,headers={},json=lambda:dict(query=dict(pages={str(p):dict(pageid=p,imageinfo=[{}]) for p in ps})))
        cheio=Mock(status_code=429,headers={'retry-after':'8'})
        with patch.object(material.requests,'get',side_effect=[cheio,ok([]),ok([1]),ok([1,2]),ok([])]) as g,patch.object(material.time,'sleep') as z:
            self.assertEqual([1,2],[p['pageid'] for p in material.acervo('old hospital ward 1900s')])
        z.assert_called_once_with(8)
        self.assertEqual('old hospital ward filetype:bitmap',g.call_args_list[2].kwargs['params']['gsrsearch'])
    def test_chatgpt_fora_pausa(self):
        def ask(k,h):raise RuntimeError('limite de uso')
        e,ops=self._cena(ask,lambda *a:None)
        self.assertIn('limite de uso',e.erro)
        self.assertEqual(1,e.ask.call_count)
        self.assertNotIn('plano B',e.avisos_txt)
    def test_fontes(self):
        s=lista()
        self.assertEqual(qa.fontes(s),[])
        for tipo in qa.OBRIGATORIAS:
            t=[dict(x,fonte='google_aberto') if x['fonte']==tipo else x for x in s]
            self.assertIn('Falta '+tipo,qa.fontes(t))
        for i in [5,6,7,8,9]:s[i]['fonte']='banco_video'
        self.assertIn('1/3',str(qa.fontes(s)))
        s[1]['ativo']=s[0]['ativo']
        self.assertIn('Cena 2',str(qa.fontes(s)))
    def test_imagem(self):
        # Dados estatísticos em memória, sem criar arquivos ou imagens.
        s=lista()[0]
        def ler(v,n):return str(qa.medir(s,3,[np.array(v,dtype=np.int16)]*n))
        self.assertIn('tela vazia',ler([255,255],4))
        self.assertIn('escura',ler([0,30],30))
        self.assertIn('parada',ler([30,180],95))
        self.assertIn('travada',ler([0,199],14))
        self.assertIn('Cena 3',ler([0,0],5))
    def test_momentos(self):
        sc=lista(6)
        m=[dict(primeira=1+i*12,ultima=3+i*12) for i in range(6)]
        self.assertEqual(qa.fontes(sc,m),[])
        self.assertTrue(qa.fontes(sc,m[:5]))
        self.assertTrue(qa.fontes(sc,m*2))
        m[0]['ultima']=5
        self.assertIn('8 a 20',str(qa.fontes(sc,m)))
    def test_html(self):
        s=lista()[:2]
        dados={'planos':[dict(foco=[10,20],de=1,para=1.1,origem=[1,2])]*2}
        self.assertIn('data-duration="10"',corte.cena_html('teste',s,dados))
        dados['planos'][0]['origem']=['texto',2]
        with self.assertRaises(ValueError):corte.cena_html('teste',s,dados)

class Fluxo(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name)/'simulacao'
        self.w=self.p/'_work'
        self.w.mkdir(parents=True)
        self.log=[]
        self.opt=dict(piloto=True,versao=1,claude=True)
        self.queda=False
        self.notas=[9]
        self.claude=0
        self.destinos=[]
        self.app=Mock(VIDEOS=self.p.parent,trava=app.trava,rodando={})
        self.app.pasta_video.return_value=str(self.p)
        self.app.estado_video.return_value={'canal':'canal4'}
        self.stub=Mock()
        self.stub.preparar=self.materiais
        self.stub.momento=self.momento
        self.stub.montar=self.montar
        self.stub.folha_final.return_value=Mock(read_bytes=lambda:b'dados simulados')
        self.stdout=redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        self.addCleanup(self.stdout.__exit__,None,None,None)
    def iniciar(self):
        c4.save(self.w/'preferencias-canal4.json',self.opt)
        e=c4.Edicao(self.p)
        def inicio():
            e.dur=60 if e.previa else 300
            e.intro=c4.read(self.w/'minuto-aprovavel.json') if e.offset else dict(cenas=[],fortes=[])
            e.words=[]
            e.guia='teste'
        e.preparar=inicio
        def resposta(key,prompt,*args,**kw):
            if key.startswith('diretor'):
                self.log.append('diretor')
                import re
                n=int(re.search(r'Exatamente (\d+)',prompt)[1])
                dur=float(re.search(r'apenas os ([\d.]+)',prompt)[1])
                return dict(conceito='conceito',blocos=[],cenas=[dict(x,visual='x',inicio=i*5,ativo=str(e.offset)+'-'+key+'-'+str(i)) for i,x in enumerate(lista(4)[:round(dur/5)])],
                            fortes=[dict(primeira=1+3*i,ultima=3+3*i,ideia='ideia') for i in range(n)])
            self.log.append(key)
            nota=self.notas.pop(0) if self.notas else 9
            return dict(proibicoes=[],beleza=nota,clareza=9,relacao=10,originalidade=8,correcoes='rever')
        e.ask=resposta
        def fake_claude(*args,**kw):
            self.claude+=1
            self.assertIn('--tools',args[0])
            self.assertEqual(args[0][args[0].index('--tools')+1],'')
            return Mock(returncode=0,stdout=json.dumps(dict(result='1\n2\n3\n4\n5\n6')))
        with patch.object(c4.shutil,'which',return_value='claude'),patch.object(c4.sp,'run',side_effect=fake_claude),patch.object(c4.sp,'Popen',side_effect=AssertionError('Não iniciar processos')),patch.object(qa,'video',return_value=[]):
            e.conduzir(self.stub,self.stub)
        return e
    def materiais(self,e):
        self.log.append('material')
        if self.queda:raise RuntimeError('Cena 2 · Storyblocks indisponível')
        for s in e.sc:
            f=e.dir/(s['ativo']+'.txt')
            f.write_text('simulado '+s['ativo'])
            s.update(arquivo=str(f.relative_to(e.w)),sha256=qa.digest(f))
    def momento(self,e,i,m,t,feedback):
        self.log.append(f'momento-{i}-{t}')
        return {'render':e.dir/'simulado.txt','folha':None}
    def montar(self,e,total):
        self.log.append('montagem')
        self.assertEqual(total['cenas'][0]['inicio'],0)
        self.assertEqual(total['cenas'][-1]['fim'],60 if e.previa else 360)
        if e.offset:self.assertEqual(total['cenas'][:12],e.intro['cenas'])
        master=Mock()
        master.replace=lambda p:self.destinos.append(p.name)
        return master
    def test_aprovar_e_reusar(self):
        with patch.object(qa,'digest',side_effect=lambda p:p.name):
            e=self.iniciar()
            self.assertEqual(self.log,['diretor','material','momento-1-0','critico-1-0','montagem'])
            self.assertEqual(c4.estado(self.p)['estado'],'revisao')
            self.assertEqual(len(e.tips),5)
            self.assertEqual(self.destinos,['primeiro-minuto.mp4'])
            self.opt['aprovado']='primeiro-minuto.mp4'
            self.iniciar()
            self.assertEqual(self.claude,2)
            self.assertEqual(c4.estado(self.p)['estado'],'pronto')
            self.assertEqual(len(c4.read(self.w/'fontes-e-notas.json')['fortes']),6)
    def test_reprovar_e_corrigir(self):
        with patch.object(qa,'digest',side_effect=lambda p:p.name):
            self.iniciar()
            self.opt.update(versao=2,feedback='mudar a abertura')
            self.iniciar()
            self.assertEqual(self.destinos,['primeiro-minuto.mp4']*2)
            self.assertEqual(self.claude,1)
            self.assertEqual(c4.estado(self.p)['estado'],'revisao')
    def test_diretor_conserta(self):
        c4.save(self.w/'preferencias-canal4.json',self.opt)
        e=c4.Edicao(self.p)
        e.dur=60;e.intro=dict(cenas=[],fortes=[]);e.words=[];e.guia='g'
        pedidos=[]
        def ask(k,texto,*a,**kw):
            pedidos.append((k,texto))
            sc=[dict(x,visual='x',inicio=i*5) for i,x in enumerate(lista()[:12])]
            if len(pedidos)==1:
                for x in sc[:2]+sc[5:8]:x['fonte']='ia_chatgpt'
            return dict(conceito='perna',blocos=[],cenas=sc,fortes=[dict(primeira=1,ultima=3,ideia='i')])
        e.ask=ask
        plano=e.diretor()
        self.assertEqual(['diretor-000','diretor-000-conserto1'],[k for k,_ in pedidos])
        self.assertIn('precisa de 6',pedidos[1][1])
        self.assertIn('"conceito": "perna"',pedidos[1][1])
        self.assertEqual(12,len(plano['cenas']))
        self.assertEqual(0,c4.read(e.c/'diretor-000.json')['cenas'][0]['inicio'])
        pedidos.clear()
        e.ask=Mock(side_effect=RuntimeError('limite'))
        with self.assertRaisesRegex(RuntimeError,'limite'):e.diretor()
        self.assertEqual(1,e.ask.call_count)
    def test_banco_e_retomada(self):
        self.queda=True
        with self.assertRaisesRegex(RuntimeError,'Storyblocks'):self.iniciar()
        self.assertNotIn('montagem',self.log)
        self.queda=False
        with patch.object(qa,'digest',side_effect=lambda p:p.name):self.iniciar()
        self.assertEqual(self.claude,1)
        self.assertIn('montagem',self.log)
    def test_simplificar(self):
        self.notas=[7,6,7,8]
        self.opt['claude']=False
        with patch.object(qa,'digest',side_effect=lambda p:p.name):self.iniciar()
        self.assertEqual(self.claude,0)
        self.assertIn('momento-1-3',self.log)
        self.assertIn('mais simples',str(c4.estado(self.p)['avisos']))
    def test_critico_recusa(self):
        self.notas=[7]*4
        with self.assertRaisesRegex(ValueError,'abaixo de 8'):self.iniciar()
        self.assertNotIn('montagem',self.log)
    def test_erro_no_app(self):
        c4.save(self.w/'preferencias-canal4.json',self.opt)
        e=c4.Edicao(self.p)
        e.preparar=Mock(side_effect=RuntimeError('Cena 3 · Envato indisponível'))
        with patch.object(c4.traceback,'print_exc'), self.assertRaises(RuntimeError):e.run()
        self.assertEqual(c4.estado(self.p)['estado'],'pausa')
        self.assertIn('Cena 3',c4.estado(self.p)['mensagem'])
    def test_bloqueio(self):
        c4.save(self.w/'estado-canal4.json',{'estado':'revisao'})
        with self.assertRaisesRegex(ValueError,'Aprove'):c4.iniciar(self.app,'simulacao')
        with self.assertRaisesRegex(ValueError,'Descreva'):c4.iniciar(self.app,'simulacao','corrigir')
        self.app.estado_video.return_value={'canal':'canal1'}
        with self.assertRaisesRegex(ValueError,'Canal Quatro'):c4.iniciar(self.app,'simulacao')

if __name__=='__main__':unittest.main(verbosity=2)
