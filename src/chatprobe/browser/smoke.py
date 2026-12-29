"""Verifica a triagem do AutoSystem e executa mensagens ou um roteiro."""

import argparse
import json
import re
from pathlib import Path
from time import monotonic
from unicodedata import normalize

if __package__:
    from .replies import HANDOFF_NOTICE, LISTEN_FOR_SUPPORT, ReplyCapture, message_text_key
    from .timing import ExecutionTiming, utc_now
    from .version import VERSION
else:
    from replies import HANDOFF_NOTICE, LISTEN_FOR_SUPPORT, ReplyCapture, message_text_key
    from timing import ExecutionTiming, utc_now
    from version import VERSION


DEFAULT_REPLY_SELECTOR = "p[lwc-20emgi50k8t]"
DEFAULT_PRODUCT = "AUTOSYSTEM"
MENEW_CNPJ = "29715444000195"
ALTERNATE_PRODUCTS = ("DEGUST", "MENEW", "NEEMO", "TASTE ONE", "Plugg.to", "Linx Commerce")
SHARED_PRODUCTS = ("D-TEF", "QR LINX", "CONECTIVIDADE")
PRODUCT_OPTIONS = (
    DEFAULT_PRODUCT, "SELLER", "Emsys", "Posto Facil", "Autosystem Ipiranga",
    "EMSYS", "Emporio", *SHARED_PRODUCTS, *ALTERNATE_PRODUCTS,
)
DEFAULT_CNPJ = "13041197000159"
DEFAULT_CUSTOMER_NAME = "Pedro Teste Automatizado"
CHAT_LAUNCHER = re.compile(
    r"olá,?\s*tem alguma pergunta|abrir (?:o )?chat|iniciar (?:uma )?conversa|conversar com (?:o )?suporte",
    re.I,
)
CHAT_INPUT = re.compile(r"(?:digite|escreva|insira) (?:a |sua |uma )?mensagem|^mensagem$", re.I)
CNPJ_REQUEST = re.compile(
    r"\b(?:inform(?:e|ar)|digit(?:e|ar)|forne[cç](?:a|er)|envi(?:e|ar)|indic(?:que|ar)|"
    r"qual (?:é|o)|precis(?:o|amos)|pass(?:e|ar))\b[^.!?]{0,80}\bCNPJ\b"
    r"|\bCNPJ\s*(?:\([^)]*(?:n[úu]meros|d[íi]gitos)[^)]*\)|\?|,?\s*por favor)",
    re.I,
)
ISSUE_REQUEST = re.compile(
    r"\bmotivo (?:do )?(?:seu )?contato\b|"
    r"\b(?:como|em que|no que) (?:(?:eu|n[oó]s) )?(?:posso|podemos) (?:te |lhe )?(?:ajudar|auxiliar)\b|"
    r"\b(?:descreva|conte|relate) (?:brevemente )?(?:o seu |seu |o )?(?:problema|dificuldade)\b",
    re.I,
)
PRODUCT_REQUEST = re.compile(
    r"\bqual (?:[ée] )?(?:o |seu |o seu )?produto\b|"
    r"\b(?:selecione|escolha|informe|digite|escreva|indique)\b[^.!?]{0,70}\bproduto\b",
    re.I,
)
NAME_REQUEST = re.compile(
    r"\b(?:"
    r"(?:qual(?: e)?|informe|informar|digite|digitar|forneca|fornecer|diga|dizer|envie|enviar|"
    r"confirme|confirmar|preciso d[eo]) (?:o )?(?:seu|teu) nome"
    r"|(?:qual(?: e)?|informe|informar|digite|digitar|forneca|fornecer) (?:o )?nome completo"
    r"|(?:seu|teu) nome(?: completo)?[\s,]*(?:por favor|\?)"
    r"|como (?:posso|podemos|devo) (?:te chamar|chamar voce|chama-l[oa]|lhe chamar)"
    r")(?!\w)"
)


def load_scenario(path):
    return parse_scenario(json.loads(path.read_text(encoding="utf-8")))


def parse_scenario(data):
    if not isinstance(data, dict):
        raise ValueError("O roteiro deve ser um objeto JSON.")
    initial = data.get("initial_message")
    steps = data.get("steps")
    if not isinstance(initial, str) or not initial.strip() or not isinstance(steps, list):
        raise ValueError("Informe initial_message e uma lista steps.")
    rules = []
    for number, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or any(
            not isinstance(step.get(key), str) or not step[key].strip()
            for key in ("when_contains", "message")
        ):
            raise ValueError(f"Passo {number}: informe when_contains e message.")
        rules.append((step["when_contains"].strip(), step["message"]))
    return initial, rules


def asks_for_customer_name(replies):
    plain = normalize("NFKD", " ".join(replies).casefold()).encode("ascii", "ignore").decode("ascii")
    return NAME_REQUEST.search(" ".join(plain.split())) is not None


def terminal_reply_reason(replies):
    if any(HANDOFF_NOTICE.match(reply) for reply in replies):
        return "human_handoff"
    text = normalize("NFKD", " ".join(replies).casefold()).encode("ascii", "ignore").decode("ascii")
    text = " ".join(text.split())
    if "como voce avalia sua experiencia de 1 a 5" in text:
        return "satisfaction_survey"
    return None


def planned_messages(messages, rules, turns, log, customer_name=None):
    for number, message in enumerate(messages):
        if rules and number:
            expected_text, _ = rules[number - 1]
            replies = turns[-1]["replies"]
            last_reply = " ".join(replies)
            if expected_text.casefold() not in last_reply.casefold():
                log(f'Roteiro interrompido: a resposta não contém "{expected_text}".')
                return
            if customer_name and asks_for_customer_name(replies):
                message = customer_name
        yield message


def guided_messages(next_message, turns):
    while (message := next_message(turns)) is not None:
        yield message


def wait_for_triage_step(destination, other_subject, log):
    visible_destination = destination.filter(visible=True)
    visible_destination.or_(other_subject).first.wait_for(state="visible", timeout=60_000)
    if visible_destination.count():
        return
    other_subject.last.click(timeout=60_000)
    log("Há casos em aberto. A opção Outro assunto foi selecionada.")
    visible_destination.wait_for(state="visible", timeout=60_000)


def chat_choice(chat, label):
    exact = isinstance(label, str)
    return chat.get_by_role("option", name=label, exact=exact).or_(
        chat.get_by_role("button", name=label, exact=exact)
    ).filter(visible=True)


def product_test_cnpj(product, configured_cnpj):
    if product.casefold() in {name.casefold() for name in ALTERNATE_PRODUCTS}:
        return MENEW_CNPJ
    return configured_cnpj


class ChatLauncherUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("O balão do chat não apareceu após as recargas.")


def main(argv=None, log=print, *, scenario=None, next_message=None, turns=None, checkpoint=None,
         on_turn=None, before_message=None, on_send=None, check_stop=None, on_stage=None):
    timing = ExecutionTiming()
    interruption = ""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Endereço do chat de homologação")
    parser.add_argument("--cnpj", default=DEFAULT_CNPJ,
                        help="CNPJ de homologação do AutoSystem (somente números)")
    parser.add_argument("--product", default=DEFAULT_PRODUCT, help="Produto selecionado na triagem")
    parser.add_argument("--customer-name", help="Nome enviado nas etapas do roteiro que pedem o nome")
    parser.add_argument("--setup-only", action="store_true",
                        help="Pare quando o bot pedir o motivo do contato")
    parser.add_argument("--reply-selector",
                        help="Seletor de cada balão do bot, dentro do iframe")
    parser.add_argument("--scenario", type=Path, help="Arquivo JSON com o roteiro")
    parser.add_argument("--non-interactive", action="store_true",
                        help="Encerre com diagnóstico se a abertura exigir intervenção")
    parser.add_argument("--headless", action="store_true", help="Execute o Chromium sem janela")
    parser.add_argument("--message", action="append", default=[],
                        help="Mensagem inicial. Se omitida, a segunda mensagem usa "
                             "Pedro Teste Automatizado.")
    parser.add_argument("--output", type=Path, default=Path("reports/smoke.json"))
    args = parser.parse_args(argv)
    args.non_interactive = args.non_interactive or args.headless
    checkpoint = checkpoint if checkpoint is not None else lambda: None
    use_events = not args.setup_only and not args.reply_selector
    rules = []
    if next_message is not None:
        messages = []
        args.reply_selector = args.reply_selector or DEFAULT_REPLY_SELECTOR
    elif args.scenario or scenario is not None:
        if args.setup_only or args.message:
            parser.error("--scenario deve ser usado sem --message e sem --setup-only.")
        try:
            initial, rules = scenario if scenario is not None else load_scenario(args.scenario)
        except (OSError, ValueError) as error:
            parser.error(f"Roteiro inválido: {error}")
        messages = [initial, *(message for _, message in rules)]
        args.reply_selector = args.reply_selector or DEFAULT_REPLY_SELECTOR
    elif not args.setup_only and (
        not args.reply_selector
        or len(args.message) not in (1, 2)
        or any(not message.strip() for message in args.message)
    ):
        parser.error("Informe --reply-selector e uma ou duas mensagens, ou use --setup-only.")
    else:
        messages = args.message
        if len(messages) == 1:
            messages = [*messages, args.customer_name or DEFAULT_CUSTOMER_NAME]

    product = args.product.strip()
    cnpj = product_test_cnpj(product, args.cnpj.strip())
    uses_alternate_menu = cnpj == MENEW_CNPJ and product.casefold() in {
        name.casefold() for name in (*ALTERNATE_PRODUCTS, *SHARED_PRODUCTS)
    }
    if not re.fullmatch(r"[0-9]{14}", cnpj):
        parser.error("Informe um CNPJ de teste com 14 dígitos.")
    if not product:
        parser.error("Informe o produto para a triagem.")

    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import expect, sync_playwright

    if turns is None:
        turns = []
    checkpoint()
    browser_start = monotonic()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chromium" if args.headless else None,
                                             headless=args.headless)
        try:
            if on_stage:
                on_stage("browser_launch_seconds", monotonic()-browser_start)
            load_start = monotonic()
            page = browser.new_page()
            if use_events:
                page.add_init_script(LISTEN_FOR_SUPPORT)
            page.goto(args.url, wait_until="domcontentloaded")
            consent = page.get_by_role("button", name="Aceitar", exact=True)
            launcher = page.get_by_role("button", name=CHAT_LAUNCHER).or_(
                page.locator("button#embeddedMessagingConversationButton, button.embeddedMessagingConversationButton")
            ).filter(visible=True).first
            max_attempts = 5
            for attempt in range(1, max_attempts + 1):
                checkpoint()
                deadline = monotonic() + 10
                try:
                    consent.filter(visible=True).or_(launcher).first.wait_for(
                        state="visible", timeout=10_000
                    )
                    if consent.is_visible():
                        consent.click(timeout=max(1, (deadline - monotonic()) * 1000))
                    launcher.wait_for(
                        state="visible", timeout=max(1, (deadline - monotonic()) * 1000)
                    )
                    break
                except PlaywrightTimeoutError:
                    if attempt == max_attempts:
                        log(f"Página aberta: {page.title() or '(sem título)'}")
                        log(f"Aviso de cookies visível: {consent.is_visible()}")
                        log(f"Botões de abertura encontrados: {launcher.count()}")
                        if args.non_interactive:
                            raise ChatLauncherUnavailable()
                        input("Recarregue no Chromium. Quando o balão aparecer, "
                              "volte ao terminal e pressione Enter. ")
                        if consent.is_visible():
                            consent.click(timeout=10_000)
                        if not launcher.filter(visible=True).count():
                            raise SystemExit("O balão do chat continua indisponível.")
                        break
                    log(f"Balão indisponível. Recarregando a página ({attempt}/{max_attempts - 1})...")
                    checkpoint()
                    page.reload(wait_until="domcontentloaded")
            checkpoint()
            launcher.click(timeout=15_000)
            frame_selector = (
                'iframe[name="embeddedMessagingFrame"]:visible, '
                'iframe[title="Bate-papo com um agente"]:visible, '
                'iframe#embeddedMessagingFrame:visible'
            )
            frames = page.locator(frame_selector)
            chat = frames.first.content_frame
            textbox = chat.get_by_role("textbox", name=CHAT_INPUT).or_(
                chat.locator("textarea, [contenteditable='true'][role='textbox']")
            ).filter(visible=True).first
            send = chat.get_by_role("button", name=re.compile(r"^enviar(?: (?:a )?mensagem)?$", re.I)
                                    ).filter(visible=True).first
            other_subject = chat_choice(chat, "Outro assunto")
            reason = chat.get_by_text(ISSUE_REQUEST).filter(visible=True)
            support = chat_choice(chat, "Suporte Técnico")
            exact_product = chat_choice(chat, product)
            product_option = chat_choice(chat, re.compile(rf"^{re.escape(product)}$", re.I))

            try:
                frames.first.wait_for(state="visible", timeout=30_000)
            except PlaywrightTimeoutError:
                raise SystemExit("O balão abriu, mas o painel do chat não apareceu. O CNPJ não foi enviado.") from None

            stage = "o pedido de CNPJ do chatbot"
            try:
                chat.get_by_text(CNPJ_REQUEST).filter(visible=True).first.wait_for(state="visible", timeout=60_000)
                checkpoint()
                stage = "o campo de mensagem para digitar o CNPJ"
                textbox.fill(cnpj, timeout=15_000)
                checkpoint()
                stage = "o botão de envio do CNPJ"
                new_reason = reason.nth(reason.count())
                send.click(timeout=15_000)
            except PlaywrightTimeoutError:
                if not args.non_interactive:
                    log(f"Não consegui acessar {stage}.")
                    input("Confira o painel no Chromium e pressione Enter para fechar. ")
                raise SystemExit(f"Triagem de CNPJ: não consegui acessar {stage}.") from None

            if on_stage:
                on_stage("chat_load_seconds", monotonic()-load_start)
            triage_start = monotonic()
            log("CNPJ enviado. Aguardando o pedido do relato ou o menu de atendimento.")
            checkpoint()
            first_step = new_reason.or_(support)
            if uses_alternate_menu:
                first_step = first_step.or_(product_option)
            try:
                wait_for_triage_step(first_step, other_subject, log)
            except PlaywrightTimeoutError:
                if uses_alternate_menu:
                    raise SystemExit(f'O chat não pediu o relato nem exibiu a opção "{product}" após o CNPJ.') from None
                raise SystemExit("O CNPJ foi enviado, mas o chat não pediu o relato nem exibiu Suporte Técnico.") from None

            def click_product():
                option = exact_product if exact_product.count() else product_option
                option.first.click(timeout=15_000)

            product_first = uses_alternate_menu and product_option.count()
            product_after_issue = not (product_first or support.count())
            if not product_after_issue:
                checkpoint()
                try:
                    if not product_first:
                        support.first.click(timeout=15_000)
                        wait_for_triage_step(product_option, other_subject, log)
                    checkpoint()
                    click_product()
                    wait_for_triage_step(new_reason, other_subject, log)
                except PlaywrightTimeoutError:
                    raise SystemExit(f'O chat não liberou o relato após selecionar o produto "{product}".') from None
                if on_stage:
                    on_stage("triage_seconds", monotonic()-triage_start)
                log("Triagem concluída. O bot pediu o motivo do contato.")
            if args.setup_only:
                if not args.non_interactive:
                    input("Pressione Enter para fechar o navegador. ")
                return

            replies = chat.locator(args.reply_selector).filter(visible=True)
            handoff = chat.get_by_text(HANDOFF_NOTICE).filter(visible=True)
            product_request = chat.get_by_text(PRODUCT_REQUEST).filter(visible=True)
            other_products = chat_choice(chat, re.compile(r"^(?:" + "|".join(map(re.escape, PRODUCT_OPTIONS)) + r")$", re.I))
            capture = ReplyCapture(page, replies, use_events=use_events, handoff=handoff)
            expect(textbox).to_be_editable()

            def scenario_log(message):
                nonlocal interruption
                interruption = message
                log(message)

            conversation = (guided_messages(next_message, turns) if next_message is not None
                            else planned_messages(messages, rules, turns, scenario_log, args.customer_name))
            outgoing = {message_text_key(cnpj)}
            if product_first:
                outgoing.add(message_text_key(product))

            def complete_product_triage(before):
                log(f'Aguardando o pedido do produto "{product}" após o relato.')
                try:
                    next_step = product_option.or_(handoff)
                    if not uses_alternate_menu:
                        next_step = next_step.or_(product_request)
                    wait_for_triage_step(next_step, other_subject, log)
                    if handoff.count():
                        return before
                    checkpoint()
                    if not product_option.count() and not other_products.count():
                        try:
                            product_option.or_(handoff).first.wait_for(state="visible", timeout=1_000)
                        except PlaywrightTimeoutError:
                            pass
                    if handoff.count():
                        return before
                    outgoing.add(message_text_key(product))
                    if product_option.count():
                        before = capture.snapshot(outgoing)
                        click_product()
                    elif (not uses_alternate_menu and product_request.count() and not other_products.count()
                          and textbox.is_editable(timeout=2_000)):
                        textbox.fill(product, timeout=15_000)
                        before = capture.snapshot(outgoing)
                        send.click(timeout=15_000)
                    else:
                        raise SystemExit(f'O produto "{product}" não está disponível nas opções do chat.')
                except PlaywrightTimeoutError:
                    raise SystemExit(f'O chat não permitiu informar o produto "{product}" após o relato.') from None
                if on_send is not None:
                    on_send()
                if on_stage:
                    on_stage("triage_seconds", monotonic()-triage_start)
                log(f'Triagem concluída. O produto "{product}" foi informado.')
                return before

            def observe(number, turn, replies):
                received_at = utc_now()
                previous = turn["replies"]
                timestamps = turn["reply_received_at"]
                common = 0
                for old, new in zip(previous, replies):
                    if old != new:
                        break
                    common += 1
                turn["replies"] = replies
                turn["reply_received_at"] = timestamps[:common] + [received_at] * (len(replies) - common)
                if on_turn is not None:
                    on_turn(number, turn)

            def save_late_handoff():
                if not turns or not (notice := capture.visible_handoff(outgoing)):
                    return False
                turn = turns[-1]
                observe(len(turns), turn, [*turn["replies"], notice])
                log("Encaminhamento para especialistas detectado. Encerrando o teste.")
                return True

            while not save_late_handoff():
                message = next(conversation, None)
                if message is None:
                    save_late_handoff()
                    break
                checkpoint()
                if before_message is not None:
                    before_message()
                if save_late_handoff():
                    break
                outgoing.add(message_text_key(message))
                textbox.fill(message)
                before = capture.snapshot(outgoing)
                sent_at = utc_now()
                send.click()
                if on_send is not None:
                    on_send()
                turn = {"message": message, "replies": [], "sent_at": sent_at, "reply_received_at": []}
                turns.append(turn)
                number = len(turns)
                if on_turn is not None:
                    on_turn(number, turn)

                if product_after_issue:
                    before = complete_product_triage(before)
                    product_after_issue = False

                log(f"Turno {number}: aguardando a resposta do bot...")
                reply = capture.wait_for_reply(before, outgoing, observe=lambda messages: observe(number, turn, messages),
                                               check_stop=check_stop)
                if reply != turn["replies"]:
                    observe(number, turn, reply)
                log(f"Turno {number}: resposta do suporte capturada.")
                if terminal_reply_reason(turn["replies"]):
                    break
        finally:
            browser.close()

    if next_message is not None or scenario is not None:
        return turns
    if turns:
        terminal = terminal_reply_reason(turns[-1]["replies"])
        outcome = "interrupted" if interruption and not terminal else "completed"
        turns[0]["test_metadata"] = {
            "test": 1, "application_version": VERSION, "status": outcome,
            "termination_reason": terminal or outcome,
            "detail": interruption if outcome == "interrupted" else "", **timing.fields(),
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(turns, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    if argv is None:
        log(f"Respostas salvas em {args.output}")


if __name__ == "__main__":
    main()
