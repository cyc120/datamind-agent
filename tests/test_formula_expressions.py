"""Formula candidates may be expressions, but never arbitrary LaTeX commands."""
import unittest

from ingestion.formula import valid_latex


class FormulaExpressionTests(unittest.TestCase):
    def test_expression_and_common_economic_math_commands(self):
        for latex in (r'\frac{P}{F}', r'F_t', r'\alpha+\beta',
                      r'\sum_{t=1}^{n}\frac{F_t}{(1+i)^t}', r'i\leq r'):
            with self.subTest(latex=latex):
                self.assertTrue(valid_latex(latex))

    def test_prose_malformed_or_unknown_commands_are_rejected(self):
        for latex in ('普通文字', 'hello', r'\frac{P}{F', r'\unknown{x}',
                      r'\write18{x}', r'x=1&y=2', r'$x=1$'):
            with self.subTest(latex=latex):
                self.assertFalse(valid_latex(latex))


if __name__ == '__main__':
    unittest.main()
