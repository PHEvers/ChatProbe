# Histórico operacional do ChatProbe

## Usar a nova área

1. Na **Fila de testes**, preencha **Nome do lote (opcional)** e execute ou agende a fila. A composição é gravada antes de abrir o navegador.
2. Em **Histórico → Lotes de testes**, localize o lote por nome, datas, produto, prompt ou mensagens. Abra-o para consultar só os testes dessa execução.
3. Em **Ações do lote**, copie ou exporte a seleção, os concluídos, as falhas ou o lote completo. Para texto com todas as tentativas, marque a opção correspondente antes de copiar ou exportar.
4. Em **Histórico → Importar histórico**, selecione um JSON exportado. A prévia mostra data, volume, conversas, tentativas e versão. Um lote existente pode ser ignorado ou importado com outro ID.
5. Para repetir cenários, use **Reexecutar lote**, **Reexecutar testes com falha** ou **Enviar selecionados à fila**. Revise o produto, ambiente, provedor, modelo e modo de execução antes de iniciar. A nova fila recebe outro ID e referencia o lote de origem quando os itens recuperados apontam para a mesma origem.
6. Em **Desempenho operacional**, filtre o universo de tentativas, abra uma tentativa para inspecionar os dados, compare as amostras de cada versão e exporte registros ou consolidados. A pontuação do atendimento continua disponível em **Testes individuais → Avaliações**.

O modo de texto simples mantém o conteúdo integral das mensagens e identifica os participantes como CLIENTE e CHATBOT. O visualizador permite pesquisar, alternar a apresentação, ocultar horários ou eventos, ampliar com Escape para fechar e recuperar a rolagem nas conversas ao vivo.

## Capturas no Windows

Capturas da aplicação com uma base de demonstração isolada, preenchida apenas para a revisão visual.

- [Visão geral](images/historico-operacional/historico-visao-geral.png)
- [Lote e conversa](images/historico-operacional/historico-lote.png)
- [Desempenho operacional](images/historico-operacional/historico-desempenho.png)

## Arquitetura e banco

O SQLite continua usando as tabelas `execution_queues`, `queue_items`, `tests`, `messages`, `events`, `test_attempts`, `api_requests` e `evaluations`. A migração 9 é aditiva e transacional:

| Estrutura | Finalidade |
| --- | --- |
| `batch_history` | Identidade, nome, datas, versão, pausa, origem e configuração pública do lote. |
| `attempt_turns` | Turnos progressivos por teste e número da tentativa. |
| `quota_history` | Leituras por tentativa com fase, hora, escopo opaco e janelas. |
| `tests.tags_json`, `tests.owner_pid` | Tags capturadas na execução e identificação local do processo para recuperação. |
| `api_requests.attempt`, `api_requests.http_status` | Associação à tentativa completa e status HTTP disponível. |

Os lotes anteriores são consultáveis quando existe uma fila persistida. Registros individuais antigos continuam consultáveis sem receber agrupamentos ou tentativas inventadas. A importação usa uma única transação, preserva a referência de origem e grava métricas importadas como histórico. O controle de cotas usa os eventos locais em `api_requests` e permanece independente.

O motor grava a tentativa antes de abrir o Chromium e atualiza sua conversa enquanto executa. O navegador, a geração de mensagens e a rotação de chaves usam os fluxos existentes. O visualizador é compartilhado entre Teste e Histórico, e a pesquisa, leitura e exportação passam pelo executor de tarefas do Histórico. A listagem de lotes usa 30 linhas por página e o painel de tentativas usa 60. A seleção de um lote carrega o índice de cenários e busca as conversas sob demanda.

## Como interpretar os números

- **Conclusão do lote** = testes concluídos ÷ testes planejados. Remoções e interrupções permanecem no plano original.
- **Conclusão por tentativa** = tentativas concluídas ÷ tentativas no filtro. **Conclusão final por teste** = testes concluídos ÷ testes com pelo menos uma tentativa no filtro.
- **Conclusão na primeira tentativa** usa só as tentativas de número 1 presentes no filtro. **Recuperação** = testes concluídos em reexecução ÷ testes reexecutados presentes no filtro.
- A duração do lote usa início e fim de sua execução. Tempos de tentativa, navegação, triagem e espera são medidos localmente. Dados ausentes aparecem como desconhecidos.
- Tokens medidos vêm do provedor. Estimativas calculadas para reservar cota aparecem separadamente. Os tokens em cache, quando informados, são exibidos separadamente e jamais somados de novo aos tokens totais.
- Os snapshots de cota mantêm janelas distintas e um identificador opaco por escopo. O saldo observado é ajustado pelas reservas pendentes, e sua ausência significa que o provedor não informou o saldo.
- **Falha operacional** é um estado técnico de execução. Limites registrados e HTTP 429 confirmado são indicadores distintos. Uma sessão encerrada pelo chatbot, um loop e a avaliação do artigo têm registros próprios.
- Os indicadores respeitam os filtros e o tamanho da amostra. A comparação entre lotes exibe as condições dos cenários selecionados para ajudar a interpretar diferenças.

## Recuperação e compatibilidade

Uma fila com sessão expirada é marcada como interrompida, preservando os itens pendentes e as conversas gravadas. Um teste individual conhecido cujo processo tenha terminado também pode ser recuperado. Use **Histórico → Lotes de testes** para reenviar itens pendentes ou interrompidos. Para continuar uma fila persistida com seu ID original, use a opção de recuperação na própria fila. A agenda continua seguindo as configurações de agendamento existentes.

Para usar um executável de antes da migração 9, mantenha previamente um backup do banco da instalação anterior. Versões antigas recusam abrir um banco com schema posterior. O arquivo SQLite fica fora do pacote Windows, no diretório de dados da aplicação.

Prompts e conversas são exportados na íntegra. Revise esses textos antes de compartilhar um arquivo. Os campos técnicos de configuração e os detalhes de falhas são sanitizados na origem.

## Validação local

O conjunto sintético para desempenho tem 1.000 lotes e 10.000 tentativas. Neste ambiente, três leituras retornaram a primeira página de lotes entre 9 e 12 ms e a primeira página operacional com seus agregados entre 163 e 188 ms. Os tempos medem as consultas ao SQLite, sem renderização, execução de testes ou chamadas externas. Não há medição comparativa do executável anterior para esse volume.

| Cenário | Verificação local |
| --- | --- |
| A — Lote de 20 testes | Resultado de 17 concluídos, 3 falhas e 85% de conclusão, isolado de outro lote com o mesmo título. |
| B — Texto completo | Participantes, mensagens multilinha, caracteres especiais e tentativa sem conversa. |
| C — Intercâmbio | Prévia, rejeição de versão inválida, duplicata, nova cópia e exclusão confirmável. |
| D e E — Reexecução e falha inicial | Duas tentativas associadas ao mesmo teste e recuperação após balão indisponível. |
| F — Limites | Reserva e cota registradas, exportadas e importadas sem alimentar novamente os contadores ativos. |
| G — Interrupção | Fila expirada preserva a mensagem parcial, encerra a tentativa aberta e mantém o teste seguinte pendente. |
| H — Prompt original | Migração mantém mensagens anteriores. Novas execuções preservam prompt e tags no histórico. |
| I — Amostras | Indicadores usam filtros e limites por tentativa, teste e versão. |
| J — Resultado e avaliação | A suíte de regressão cobre a leitura separada das avaliações. |

O fluxo de homologação com provedores reais e o tempo de navegação entre telas em uma estação de trabalho permanecem para validação. A suíte local usa simulações do chatbot e do provedor. O teste automatizado de menus aciona o callback do Tk, e as capturas usam uma base isolada de demonstração.

### Limitações desta entrega

- A tabela operacional ordena a página visível. A lista de versões exibe todas as amostras que correspondem aos filtros da consulta.
- O histórico de cotas está disponível nos detalhes da tentativa. Os gráficos de API agregam ocorrências de limite, e o saldo por janela permanece no snapshot.
- Os tempos de inicialização, triagem e espera são registrados quando observáveis pelo motor. Séries históricas de pausa e de tempo de espera por resposta dentro do painel ainda têm cobertura parcial.
- A lista de lotes inclui filas persistidas de versões anteriores. O detalhamento fica limitado aos campos existentes no banco de origem.

## Modelo de prompt

Em **Biblioteca → Importar → Copiar modelo JSON**, cada item contém `title`, `tags` e `prompt`. Preencha **Características do cliente**, **Relato inicial** e **Frases de contextualização**. Nos modos de IA, o relato é enviado literalmente quando o chatbot pede o motivo do contato. O perfil e os fatos adicionais orientam as respostas posteriores. Há cinco linhas sugeridas no modelo e o usuário pode acrescentar outras. Prompts antigos em texto livre e o campo legado `titulo` continuam aceitos.
