# Validação do ChatProbe 9.2.0 no Windows

As imagens são capturas da interface executada no Windows com um banco isolado e dados demonstrativos. O monitor estava sem uso ao ser capturado.

| Aba | Tema claro | Tema escuro |
| --- | --- | --- |
| Teste | [Claro](images/modernizacao/teste-claro.png) | [Escuro](images/modernizacao/teste-escuro.png) |
| Fila de testes | [Claro](images/modernizacao/fila-claro.png) | [Escuro](images/modernizacao/fila-escuro.png) |
| Biblioteca | [Claro](images/modernizacao/biblioteca-claro.png) | [Escuro](images/modernizacao/biblioteca-escuro.png) |
| Histórico | [Claro](images/modernizacao/historico-claro.png) | [Escuro](images/modernizacao/historico-escuro.png) |
| Configurações | [Claro](images/modernizacao/configuracoes-claro.png) | [Escuro](images/modernizacao/configuracoes-escuro.png) |

[Importação JSON](images/modernizacao/importacao-json.png) ·
[Credenciais](images/modernizacao/credenciais.png) ·
[Perfil Noturno](images/modernizacao/perfil-noturno.png) ·
[Monitor de consumo](images/modernizacao/monitor-consumo.png)

## Roteiro de conferência

1. Abra o executável da versão e verifique o rótulo abaixo do título. Navegue pelas cinco abas e alterne entre os temas em Configurações → Aparência.
2. Na Biblioteca, crie uma coleção para AutoSystem e outra com o mesmo nome para um produto diferente. Salve dois prompts seguidos na primeira coleção. Abra um dos prompts, edite e confira a revisão.
3. Importe o arquivo de exemplo da Biblioteca. Repita a importação para conferir os duplicados, desmarque um caso na prévia e experimente cancelar antes de confirmar.
4. Na Fila de testes, adicione a coleção, filtre por produto, marque itens e use Remover selecionados. Fora de uma execução, use Ctrl + Z para desfazer.
5. Alterne entre Normal e Noturno e confirme os intervalos de cada perfil. Abra o monitor, configure limites de teste e confira o saldo preventivo.
6. Num ambiente de homologação autorizado, use uma credencial válida para verificar modelo e conexão. O aplicativo deve manter o provedor e o modelo após uma recuperação.

A suíte de regressão usa provedores simulados, relógios controlados e SQLite temporário. A verificação de layout incluiu janelas compactas e tamanhos solicitados de 1366 × 768, 1920 × 1080 e 2560 × 1440, variando a escala do Tk. A escala física de monitores separados pode ser validada com o roteiro acima.
