import unittest
from unittest.mock import Mock

from src.chatprobe.browser.smoke import (
    CNPJ_REQUEST, DEFAULT_CNPJ, ISSUE_REQUEST, MENEW_CNPJ, PRODUCT_OPTIONS, PRODUCT_REQUEST,
    product_test_cnpj, wait_for_triage_step,
)


class TriageTests(unittest.TestCase):
    def test_products_from_the_alternate_menu_use_the_expected_cnpj(self):
        exclusive = ("DEGUST", "MENEW", "NEEMO", "TASTE ONE", "Plugg.to", "Linx Commerce")
        shared = ("QR LINX", "D-TEF", "CONECTIVIDADE")
        self.assertTrue(set(exclusive + shared).issubset(PRODUCT_OPTIONS))
        for product in exclusive:
            with self.subTest(product=product):
                self.assertEqual(product_test_cnpj(product.lower(), DEFAULT_CNPJ), MENEW_CNPJ)
        for product in shared:
            with self.subTest(product=product):
                self.assertEqual(product_test_cnpj(product, DEFAULT_CNPJ), DEFAULT_CNPJ)
                self.assertEqual(product_test_cnpj(product, MENEW_CNPJ), MENEW_CNPJ)

    def setUp(self):
        self.destination = Mock()
        self.visible = self.destination.filter.return_value
        self.other_subject = Mock()
        self.log = Mock()

    def test_selects_other_subject_before_waiting_for_the_next_step(self):
        self.visible.count.return_value = 0
        order = Mock()
        order.attach_mock(self.other_subject.last.click, "click")
        order.attach_mock(self.visible.wait_for, "wait_for_next_step")

        wait_for_triage_step(self.destination, self.other_subject, self.log)

        self.visible.or_.assert_called_once_with(self.other_subject)
        self.assertEqual([call[0] for call in order.mock_calls], ["click", "wait_for_next_step"])
        self.log.assert_called_once()

    def test_proceeds_directly_when_the_next_step_is_visible(self):
        self.visible.count.return_value = 1

        wait_for_triage_step(self.destination, self.other_subject, self.log)

        self.other_subject.last.click.assert_not_called()
        self.visible.wait_for.assert_not_called()
        self.log.assert_not_called()

    def test_recognizes_alternative_cnpj_requests(self):
        for text in ("Informe, por gentileza, o CNPJ da empresa.", "Digite seu CNPJ com 14 dígitos.",
                     "Qual é o CNPJ?", "CNPJ (somente números)", "Pode me passar seu CNPJ?"):
            with self.subTest(text=text):
                self.assertRegex(text, CNPJ_REQUEST)
        self.assertNotRegex("O CNPJ informado é inválido.", CNPJ_REQUEST)

    def test_recognizes_prompts_in_both_triage_orders(self):
        for text in ("Como posso te ajudar hoje?", "Em que podemos ajudar?", "Qual é o motivo do seu contato?"):
            with self.subTest(issue=text):
                self.assertRegex(text, ISSUE_REQUEST)
                self.assertNotRegex(text, PRODUCT_REQUEST)
        for text in ("Qual produto você está utilizando?", "Informe o nome do produto", "Selecione o produto:"):
            with self.subTest(product=text):
                self.assertRegex(text, PRODUCT_REQUEST)
                self.assertNotRegex(text, ISSUE_REQUEST)
