# Guia do ChatProbe

A partir da versão 9.2.20, as cotas internas geram avisos de consumo sem pausar a fila. Em **Configurações → Consumo**, desligue **Avisar ao exceder cotas internas** ou selecione **Zerar contagem interna** para iniciar uma nova janela local. O histórico e o consumo efetivo na API são preservados. Quando o provedor recusa uma chamada e as retentativas se esgotam, o ChatProbe registra a ocorrência e segue com os demais testes.


Para consultar lotes, importar históricos e avaliar a estabilidade da execução, veja [Histórico operacional](historico-operacional.md). 9.2

## Primeiro teste

1. Abra o ChatProbe no Windows. Em Configurações → Geral, informe a URL de homologação autorizada, o nome e o CNPJ de teste.
2. Em Configurações → Provedores, cole sua chave da Groq e clique em **Validar e salvar chave**. Após a validação, a chave é usada automaticamente no Teste e na Fila. Para executar um Roteiro JSON ou escolher outro serviço, ative **Opções avançadas de provedores**.
3. Na aba Teste, selecione o produto, escreva o prompt e clique em Iniciar teste. A conversa capturada aparece à direita. Use Ctrl + A sobre a conversa ou o menu Selecionar texto para copiar trechos específicos. Em Mais opções, ajuste o número de testes, o paralelismo e o limite de interações.
4. Consulte Execuções no Histórico para localizar resultados e o painel Eventos para ver tentativas, horários e chamadas. Selecione testes e use Avaliações ou Regressões.

## Credenciais de IA

Para configurar várias chaves, ative **Opções avançadas de provedores**. Em Provedores → Gerenciar provedores, salve o perfil e abra Gerenciar credenciais. Adicione chaves com nomes, habilite as desejadas e escolha a estratégia. O modo Chave fixa usa a credencial selecionada. Round Robin alterna por teste, Menor carga prioriza a credencial com menos testes ativos e Prioridade tenta manter a chave principal. Habilite a troca em caso de falha de autenticação se quiser usar uma alternativa válida. Se todas as credenciais aplicáveis ficarem indisponíveis, os testes pendentes permanecem recuperáveis na fila salva.

As chaves ficam no Gerenciador de Credenciais do Windows. A tabela mostra o uso conhecido pelo ChatProbe. O provedor e o modelo são mantidos durante as tentativas. Todas as chaves do perfil usam a mesma cota. Na ausência de um grupo explícito, o endereço do provedor define o agrupamento. Para coordenar perfis que compartilham uma cota, configure o mesmo grupo em cada perfil e ajuste RPM, RPD, TPM e TPD nos limites globais e de modelo.

## Fila Normal e Noturna

Escolha Normal ou Noturno no seletor da fila. A opção Mais opções → Configurar perfil da fila altera apenas o perfil selecionado. Por padrão, Noturno usa um teste simultâneo, 180 s entre testes, 20 s entre mensagens, 20 s entre chamadas à API, margem de 30% e recuperação automática por limite. O tema claro ou escuro é independente da execução. Agendar usa o relógio do computador. Deixe o aplicativo aberto e o computador acordado.

Marque itens na lista ou use Ctrl + clique, Shift + clique e Ctrl + A para selecionar os removíveis visíveis. Use Delete para confirmar a remoção, Esc para desmarcar e Ctrl + Z para desfazer a última remoção fora da execução. Em Ações da fila há opções para limpar todos os itens removíveis ou apenas finalizados. Itens ativos e conversas pausadas ficam protegidos enquanto a sessão estiver aberta. A Biblioteca e o Histórico preservam seus registros.

Se o balão do chat seguir indisponível após as recargas, o ChatProbe fecha a primeira sessão, aguarda o intervalo configurável (30 s por padrão) e realiza uma segunda tentativa isolada. A segunda tentativa permanece no mesmo teste. Em caso de falha nas duas sessões, a fila passa ao próximo cenário.

## Consumo

Configurações → Consumo oferece cinco níveis de TPM. Ajustes detalhados aceita um limite preciso, os intervalos independentes, cotas de execução e a margem preventiva. O medidor do cabeçalho usa os últimos 60 s. O gráfico contém 15 faixas móveis de 60 s, o total, o pico e a média do total dividida por 15. O símbolo ≈ indica que há estimativas. Chamadas com falha sem uso conhecido aparecem separadamente no gráfico. A cota e o saldo preventivo usam os limites configurados. Cabeçalhos reconhecidos de cota também podem restringir chamadas. O consumo exibido é local e pode diferir do total da organização no provedor.

## Biblioteca e importação JSON

1. Em Biblioteca → Coleções, crie uma coleção, escolhendo o produto. Coleções antigas sem um produto conhecido aparecem em A classificar. Abra Editar na área Coleções para atribuir o produto correspondente.
2. Escolha a coleção e preencha Produto, Título, Tags e Prompt. Salvar prompt mantém o produto e a coleção para o próximo cadastro. Editar um prompt existente mantém suas revisões e os dados legados de avaliação.
3. Com a coleção selecionada, clique em Importar JSON. Use um arquivo UTF-8 contendo uma lista de objetos com titulo, tags (lista de textos, que pode estar vazia) e prompt. Use Importar → Copiar modelo JSON para obter um exemplo.
4. Na prévia, filtre pela seleção de linhas, confira os inválidos e escolha ignorar duplicados ou importar como novos. A gravação acontece ao confirmar. Os textos, quebras de linha, acentos e Markdown são preservados.
5. Para executar, escolha Abrir no Teste ou Adicionar à fila nas ações. Na Fila de testes, Adicionar coleção inclui todos os prompts da coleção compatíveis com o modo ativo.

Exemplo:

    [{"titulo":"Impressão fiscal","tags":["Cupom"],"prompt":"A venda foi finalizada, mas o cupom não saiu."}]

## Arquivos locais

Configurações → Dados indica a pasta dos relatórios. Em Ajuda, use Criar backup para guardar as configurações e os dados do ChatProbe. As credenciais do Windows são administradas separadamente. Consulte o Histórico para exportar as execuções selecionadas.
