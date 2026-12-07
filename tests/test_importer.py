import unittest

from app.importer import parse_groups, put_in_rows


class ImporterTests(unittest.TestCase):
    def test_accounting_descriptions_with_document_number_and_missing_debit(self):
        rows = [
            ["Дата", "Документ", "Дебет", "Кредит"],
            ["14.01.26", "Оплата (3 от 14.01.2026)", "6 200,00", ""],
            ["31.01.26", "Приход (546 от 31.01.2026)", "", "6 646,00"],
        ]
        records, warnings = parse_groups([("Таблица", enumerate(rows, 1))])
        self.assertEqual([(r["number"], r["amount"]) for r in records], [("3", "6200.00"), ("546", "6646.00")])
        self.assertEqual(warnings, [])

    def test_pdf_splits_credit_from_the_next_blocks_date(self):
        lines = [
            [(35, 54, "Дата"), (110, 150, "Документ"), (195, 220, "Дебет"), (253, 279, "Кредит"),
             (335, 354, "Дата"), (410, 450, "Документ"), (495, 520, "Дебет"), (553, 579, "Кредит")],
            [(25, 55, "30.01.26"), (80, 140, "УПД № 546"), (282, 322, "6 646,00"),
             (325, 355, "30.01.26"), (380, 440, "УПД № 546"), (500, 540, "6 646,00")],
        ]
        items = [(index * 15, left, right, 8, value)
                 for index, line in enumerate(lines) for left, right, value in line]
        left, right = put_in_rows(items)
        for block in (left, right):
            records, warnings = parse_groups([("Страница", enumerate(block, 1))])
            self.assertEqual([(r["number"], r["date"], r["amount"]) for r in records],
                             [("546", "30.01.2026", "6646.00")])
            self.assertEqual(warnings, [])

    def test_period_heading_does_not_create_an_operation(self):
        records, warnings = parse_groups([("Текст", enumerate([
            ["За период с 14.01.2026 по 28.09.2026"],
            ["30.01.26", "Накладная № 546", "6 646,00"],
        ], 1))])
        self.assertEqual([(r["number"], r["amount"]) for r in records], [("546", "6646.00")])
        self.assertEqual(warnings, [])
