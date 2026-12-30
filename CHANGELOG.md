# Changelog

## 30.12.2026-9.2.22

- Define a Groq como padrão e simplifica o cadastro para colar, validar e salvar uma única chave.
- Reúne outros modos e perfis em opções avançadas, com acesso às configurações já existentes.

## 29.12.2026-9.2.21

- Atualiza os temas claro e escuro, suaviza cantos, ícones e balões da conversa e renderiza a janela com o DPI do Windows.
- Simplifica o cabeçalho e melhora a hierarquia visual da Biblioteca de prompts.

## 18.12.2026-9.2.20

- Cotas internas passam a gerar avisos e contagens sem interromper a fila. É possível desativar os avisos ou zerar a contagem interna preservando o histórico.
- Limites respondidos pelo provedor são contabilizados à parte e a fila segue com os outros testes se uma chamada não puder ser concluída.

## 18.12.2026-9.2.19

- Fila informa o motivo da espera, previsão de liberação e orçamento de espera nas interrupções por cota.

## 17.12.2026-9.2.18

- Histórico de lotes com plano preservado, importação e exportação, reexecução pela fila e comparação.
- Tentativas progressivas com conversas próprias, snapshots de cotas e indicadores operacionais por versão.
- Visualizador com cópia em texto simples, navegação de lote e busca na conversa.

## 16.12.2026-9.2.17

- O modelo de importação da Biblioteca mantém título, tags e prompt e inclui perfil do cliente, relato literal e contextualização.

## 16.12.2026-9.2.16

- O menu alternativo do Cortex inclui DEGUST, NEEMO, TASTE ONE, Plugg.to e Linx Commerce, além de MENEW. QR LINX, D-TEF e CONECTIVIDADE aceitam o CNPJ alternativo nas configurações.

## 15.12.2026-9.2.15

- O produto MENEW pode ser usado em testes, coleções e filas. A triagem usa o CNPJ vinculado e seleciona MENEW no menu do Cortex.

## 15.12.2026-9.2.14

- A navegação reaproveita listas da Biblioteca, da Fila e do Histórico. A atualização de um teste na fila altera apenas a linha correspondente quando o filtro de estado está em Todos.

## 15.12.2026-9.2.13

- A triagem envia o relato após o CNPJ, informa o produto quando solicitado e aguarda a resposta do artigo para continuar o teste. Chats que ainda usam o menu Suporte Técnico continuam aceitos.

## 08.12.2026-9.2.12

- O menu Coleções abre uma lista de ações na Biblioteca. Formulários, versões, prévia de importação e seleção de coleções na fila aparecem na janela principal.

## 08.12.2026-9.2.11

- O ChatProbe também detecta o aviso de encaminhamento diretamente no balão do chat, salva a mensagem e conclui o teste sem enviar outra interação.

## 27.11.2026-9.2.10

- A preparação de testes ganhou cartões de configuração, cenário e controle de execução. O editor mostra a estimativa de tokens e permite limpar o prompt.

## 27.11.2026-9.2.9

- A área Conversa do teste ganhou navegação por resultados, indicadores de estado, métricas e busca nas mensagens.

## 27.11.2026-9.2.8

- Cada versão Windows reúne o ZIP, o executável e a pasta de dependências em dist/ChatProbe-<data-versão>/. As versões anteriores são preservadas.

## 27.11.2026-9.2.7

- O perfil noturno reduz a espera padrão para 3 minutos entre testes e 20 segundos entre mensagens e chamadas à API.

## 26.11.2026-9.2.6

- A conversa do teste permite navegar pelos resultados com os botões Anterior e Próxima e mostra a posição atual.

## 26.11.2026-9.2.5

- Os testes terminam automaticamente quando o bot exibe a pesquisa de satisfação ou anuncia o encaminhamento para especialistas. A última resposta e o motivo ficam no relatório.

## 26.11.2026-9.2.4

- Corrigido o carregamento de perfis Groq com barras duplicadas no endereço, preservando as chaves cadastradas.

## 26.11.2026-9.2.3

- Perfis Groq identificam o aplicativo da mesma forma que o modo Groq direto. As mensagens de conexão distinguem bloqueios de acesso de chaves recusadas.

## 26.11.2026-9.2.2

- As janelas de provedores e chaves acompanham o tema do aplicativo e explicam os campos de configuração.
- O teste de conexão usa a chave informada ou a selecionada pelo perfil e informa quando o provedor recusa o acesso.

## 26.11.2026-9.2.1

- Relatórios JSON usam o nome AAAA-MM-DD-TestesChat.json. Quando necessário, o salvamento automático acrescenta um número e preserva os arquivos anteriores.

## 25.11.2026-9.2.0

- Perfis de IA aceitam credenciais nomeadas com seleção fixa, Round Robin, menor carga ou prioridade. As cotas são compartilhadas. O failover é restrito a falhas de credencial.
- A fila mantém perfis Normal e Noturno independentes. O monitor mostra métricas locais por minuto e uma janela móvel de 15 minutos.
- A falha do balão após as recargas aciona uma única reexecução e mantém as tentativas no Histórico.
- A fila oferece pesquisa, filtros, seleção por caixas, remoção em lote e desfazer fora de uma execução ativa.
- A Biblioteca agrupa coleções por produto, simplifica o editor e importa listas JSON com prévia e controle de duplicidade.
- A interface usa uma paleta mais vibrante nos dois temas e reorganiza a apresentação das configurações e dos controles de execução.

## 25.11.2026-9.1.2

- Produto selecionável na Biblioteca e importação de coleções inteiras para a fila.
