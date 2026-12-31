"""Teste rapido sem o Claude:  python testar.py "Cornell University" """
import sys
import fontes

consulta = " ".join(sys.argv[1:]) or "Cornell University"
itens, erros = fontes.buscar(consulta, por_fonte=2)
print(f'\nBusca: "{consulta}" -> {len(itens)} imagens\n')
for it in itens:
    print(f"[{it['fonte']:<11}] {it['titulo'][:60]:<60} | {it['licenca']}")
print()
for f in fontes.TODAS:
    if f in erros:
        print(f"  {f:<11} ERRO: {erros[f]}")
    elif any(i["fonte"] == f for i in itens):
        print(f"  {f:<11} ok")
    else:
        print(f"  {f:<11} sem resultado (ou falta chave no config.json)")
