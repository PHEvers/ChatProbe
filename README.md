# ChatProbe

O ChatProbe é uma ferramenta de QA para testar chatbots pela interface web. Ele simula o cliente com um roteiro JSON ou com IA, registra a conversa e organiza as evidências de testes individuais e de lotes.

## Novidades da versão 9.2.22

- A Groq é o modo inicial. O cadastro tem um único campo e valida a chave antes de salvá-la. Outros provedores, Ollama e Roteiro JSON ficam nas opções avançadas.

### Melhorias das versões recentes

- Interface do Windows mais nítida, com cantos, ícones e balões suavizados nos temas claro e escuro. A Biblioteca ganhou um cabeçalho mais compacto e mais espaço para editar prompts.
- Histórico com lotes isolados, tentativas, comparação de resultados, indicadores operacionais, exportação em TXT e importação e exportação em JSON.
- As cotas internas do desktop geram avisos e contagens sem pausar a fila. Em **Configurações → Consumo**, é possível desativar os avisos ou reiniciar a contagem local. Quando uma recusa por limite do provedor persiste após as tentativas configuradas, o ChatProbe registra o teste afetado e segue para o próximo.

As mudanças por versão estão no [changelog](CHANGELOG.md).

## Começar no Windows

1. Extraia o ZIP da versão e abra `ChatProbe.exe`. Mantenha a pasta `_internal` ao lado do executável. O pacote inclui o Chromium.
2. Em **Configurações → Geral**, informe a URL do ambiente autorizado de homologação e os dados de teste. Em **Configurações → Provedores**, cole a chave da Groq e clique em **Validar e salvar chave**.
3. Na aba **Teste**, escolha um produto e use o [roteiro do cupom fiscal](examples/prompts/cupom-nao-impresso.json). Para executar cenários em lote, adicione os itens na **Fila de testes** ou pela **Biblioteca**.
4. Consulte a conversa em **Histórico**. O status operacional registra como o teste terminou. A aprovação do atendimento depende da revisão dos critérios e das mensagens.

Para usar outro provedor, configurar várias credenciais ou rodar sem API com **Roteiro JSON**, ative **Opções avançadas de provedores**. Os perfis já cadastrados ficam disponíveis nesse painel. O Ollama exige o servidor local e um modelo instalado.

| Área | O que você pode fazer |
| --- | --- |
| **Teste** | Executar um cenário, limitar as interações e consultar a conversa. |
| **Fila de testes** | Nomear, agendar ou recuperar um lote e ajustar testes simultâneos e intervalos. |
| **Biblioteca** | Organizar prompts por produto e coleção, usar tags e importar cenários pelo [modelo JSON](examples/prompt-import.json). |
| **Histórico** | Abrir um lote isolado, consultar tentativas, comparar execuções e trocar evidências por TXT ou JSON. |
| **Configurações** | Ajustar provedores, credenciais, consumo, aparência e pastas. |

## Gerar o pacote Windows

Na raiz do clone, use o PowerShell com Python 3.11 ou superior.

```powershell
.\build-windows.ps1
```

Se o interpretador estiver disponível como `py`, use `.\build-windows.ps1 -Python py`. O script prepara o ambiente e gera `dist/ChatProbe-<data-versão>/` com o executável, as dependências em `_internal/` e o ZIP. O arquivo [VERSION](VERSION) define o rótulo da distribuição.

Na pasta local de trabalho **QA teste bot**, `Programa/` guarda cópias do código-fonte das três versões mais recentes e `Builds/` reúne as distribuições completas. A saída de uma compilação nova continua no `dist/` do clone. O fluxo **Pacote Windows** do GitHub Actions gera um ZIP como artefato quando a compilação termina com sucesso. [GitHub Actions](https://github.com/PHEvers/ChatProbe/actions)

## Desenvolver e testar

Execute os comandos na raiz do clone, em um ambiente virtual ativo.

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m app.desktop
python -m unittest discover -s tests -v
```

A interface web local roda com `python -m streamlit run app/app.py --server.address 127.0.0.1`. No WSL ou Linux, as bibliotecas de sistema do Chromium podem exigir `python -m playwright install --with-deps chromium`.

## Organização do repositório

| Caminho | Responsabilidade |
| --- | --- |
| `app/desktop.py` | Entrada do aplicativo desktop para Windows. |
| `app/app.py` | Interface web local em Streamlit. |
| `src/chatprobe/desktop_*.py` | Telas, tema e componentes da interface desktop. |
| `src/chatprobe/browser/` | Automação do navegador e captura das mensagens. |
| `src/chatprobe/runner/` | Interpretação de cenários, execução de testes e consumo de API. |
| `src/chatprobe/storage/` | Persistência SQLite, Biblioteca, fila e histórico. |
| `src/chatprobe/evaluation/` | Avaliação de conversas e armazenamento das evidências. |
| `tests/` e `examples/` | Testes automatizados e exemplos de uso. |
| `docs/` | Guias, validações e andamento do projeto. |
| `.github/workflows/` | Automação de compilação e verificação no Windows. |

Os relatórios, o banco SQLite, as credenciais e os arquivos de compilação são dados locais. No Windows, preferências e banco ficam em `%LOCALAPPDATA%\ChatProbe`. Use exemplos fictícios em commits e revise conversas antes de compartilhá-las.

## Documentação

- [Guia do aplicativo](docs/guia-chatprobe.md)
- [Histórico de lotes e indicadores](docs/historico-operacional.md)
- [Biblioteca de prompts](docs/fase-6-biblioteca.md)
- [Distribuição e backup](docs/fase-7-distribuicao.md)
- [Avaliação e regressão](docs/fase-8-avaliacao.md)
- [Andamento e próximos passos](docs/status-do-projeto.md)
